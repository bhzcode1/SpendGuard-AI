"""Authentication, account management, privacy export, secure erasure, and audit log endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.deps import client_ip, get_current_user, write_audit
from app.models import AuditLog, Product, ProductEvent, Receipt, RefreshToken, User
from app.schemas import (
    AuditLogOut,
    LoginRequest,
    LogoutRequest,
    PasswordChangeRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
    UserUpdateRequest,
)
from app.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from app.storage import get_storage

router = APIRouter(tags=["auth"])


async def _issue_tokens(
    db: AsyncSession,
    user: User,
    device_name: str,
    family_id: uuid.UUID | None = None,
) -> TokenResponse:
    settings = get_settings()
    access_token, _jti, expires_at = create_access_token(user.id, user.email)
    raw_refresh = generate_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(raw_refresh),
        family_id=family_id or uuid.uuid4(),
        device_name=device_name[:120],
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(rt)
    await db.flush()
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_at=expires_at,
        user=UserOut.model_validate(user),
    )


REFRESH_COOKIE_NAME = "sg_refresh"


def _set_refresh_cookie(response: Response, raw_token: str, request: Request) -> None:
    settings = get_settings()
    secure = settings.effective_cookie_secure(
        scheme=request.url.scheme,
        forwarded_proto=request.headers.get("x-forwarded-proto", ""),
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=secure,
        path=f"{settings.api_prefix}/auth",
        max_age=settings.refresh_token_expire_days * 86400,
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=f"{settings.api_prefix}/auth",
        samesite=settings.cookie_samesite,
        secure=settings.effective_cookie_secure(),
    )


@router.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    email = body.email.lower().strip()
    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    user = User(
        email=email,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        default_currency=body.default_currency.upper(),
        locale=body.locale,
    )
    db.add(user)
    await db.flush()
    tokens = await _issue_tokens(db, user, "web")
    await write_audit(db, "auth.register", user_id=user.id, entity_type="user", entity_id=user.id, ip=client_ip(request))
    await db.commit()
    _set_refresh_cookie(response, tokens.refresh_token, request)
    return tokens


@router.post("/auth/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    email = body.email.lower().strip()
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        await write_audit(db, "auth.login_failed", ip=client_ip(request), metadata={"email_hash": hash_token(email)[:16]})
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    tokens = await _issue_tokens(db, user, body.device_name)
    await write_audit(
        db, "auth.login", user_id=user.id, entity_type="user", entity_id=user.id,
        ip=client_ip(request), metadata={"device": body.device_name},
    )
    await db.commit()
    _set_refresh_cookie(response, tokens.refresh_token, request)
    return tokens


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw_token = body.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token missing.")
    hashed = hash_token(raw_token)
    res = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hashed))
    token_row = res.scalar_one_or_none()
    if token_row is None:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")

    now = datetime.now(UTC)
    exp = token_row.expires_at if token_row.expires_at.tzinfo else token_row.expires_at.replace(tzinfo=UTC)
    if token_row.revoked_at is not None:
        # Token reuse detected! Revoke entire token family immediately to neutralize stolen tokens.
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token_row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await write_audit(
            db, "auth.refresh_reuse_detected", user_id=token_row.user_id,
            ip=client_ip(request), metadata={"family_id": str(token_row.family_id)},
        )
        await db.commit()
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token already used; session revoked.")

    if exp <= now:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired.")

    user_res = await db.execute(select(User).where(User.id == token_row.user_id, User.is_active.is_(True)))
    user = user_res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive.")

    token_row.revoked_at = now
    new_tokens = await _issue_tokens(db, user, body.device_name, family_id=token_row.family_id)
    await db.commit()
    _set_refresh_cookie(response, new_tokens.refresh_token, request)
    return new_tokens


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    body: LogoutRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(UTC)
    raw_token = body.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_token:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw_token), RefreshToken.user_id == user.id)
            .values(revoked_at=now)
        )
    else:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    await write_audit(db, "auth.logout", user_id=user.id, ip=client_ip(request))
    await db.commit()
    _clear_refresh_cookie(response)


@router.get("/account/me", response_model=UserOut)
async def get_me(user: User = Depends(get_current_user)):
    return user


@router.patch("/account/me", response_model=UserOut)
async def update_me(
    body: UserUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.default_currency is not None:
        user.default_currency = body.default_currency.upper()
    if body.locale is not None:
        user.locale = body.locale
    if body.notification_prefs is not None:
        user.notification_prefs = body.notification_prefs.model_dump()
    await write_audit(db, "account.update", user_id=user.id, ip=client_ip(request))
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/account/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    # Revoke existing refresh tokens after password change
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await write_audit(db, "account.password_changed", user_id=user.id, ip=client_ip(request))
    await db.commit()


@router.get("/account/export")
async def export_account_data(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """GDPR/DPDP personal data portability export (JSON)."""
    receipts = list((await db.execute(select(Receipt).where(Receipt.user_id == user.id))).scalars())
    products = list((await db.execute(select(Product).where(Product.user_id == user.id))).scalars())
    events = list((await db.execute(select(ProductEvent).where(ProductEvent.user_id == user.id))).scalars())
    await write_audit(db, "account.export", user_id=user.id, ip=client_ip(request))
    await db.commit()
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "user": UserOut.model_validate(user).model_dump(mode="json"),
        "receipts": [
            {
                "id": str(r.id),
                "merchant_name": r.merchant_name,
                "merchant_gstin": r.merchant_gstin,
                "invoice_number": r.invoice_number,
                "purchase_date": r.purchase_date.isoformat() if r.purchase_date else None,
                "currency": r.currency,
                "total_amount": str(r.total_amount) if r.total_amount is not None else None,
                "tax_total": str(r.tax_total) if r.tax_total is not None else None,
                "category": r.category,
                "warranty_expiry": r.warranty_expiry.isoformat() if r.warranty_expiry else None,
                "return_deadline": r.return_deadline.isoformat() if r.return_deadline else None,
                "serial_number": r.serial_number,
                "is_verified": r.is_verified,
            }
            for r in receipts
        ],
        "products": [
            {
                "id": str(p.id),
                "name": p.name,
                "brand": p.brand,
                "model_number": p.model_number,
                "serial_number": p.serial_number,
                "category": p.category,
                "purchase_date": p.purchase_date.isoformat() if p.purchase_date else None,
                "purchase_price": str(p.purchase_price) if p.purchase_price is not None else None,
                "warranty_expiry": p.warranty_expiry.isoformat() if p.warranty_expiry else None,
                "total_repair_cost": str(p.total_repair_cost),
            }
            for p in products
        ],
        "lifecycle_events": [
            {
                "id": str(e.id),
                "product_id": str(e.product_id),
                "event_type": e.event_type,
                "event_date": e.event_date.isoformat(),
                "title": e.title,
                "cost": str(e.cost) if e.cost is not None else None,
            }
            for e in events
        ],
    }


@router.delete("/account/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Secure erasure: deletes stored invoice blobs and cascades database records."""
    uid = user.id
    await write_audit(db, "account.deleted", user_id=None, entity_type="user", entity_id=uid, ip=client_ip(request))
    await db.execute(delete(User).where(User.id == uid))
    await db.commit()
    get_storage().delete_user_directory(uid)


@router.get("/account/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(AuditLog)
        .where(AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return list(res.scalars())
