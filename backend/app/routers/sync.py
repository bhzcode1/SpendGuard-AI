"""Offline-first synchronization protocol: delta pull, optimistic push, and explicit conflict resolution."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user
from app.models import Notification, Product, Receipt, SyncConflict, User
from app.schemas import SyncConflictOut, SyncPushRequest, SyncResolveRequest

router = APIRouter(prefix="/sync", tags=["sync"])

_RECEIPT_MUTABLE = {
    "merchant_name", "merchant_gstin", "invoice_number", "purchase_date", "currency",
    "subtotal", "tax_total", "total_amount", "category", "payment_method",
    "serial_number", "warranty_expiry", "return_deadline", "notes", "is_verified",
}
_PRODUCT_MUTABLE = {
    "name", "brand", "model_number", "serial_number", "category",
    "purchase_date", "purchase_price", "currency", "merchant_name",
    "warranty_months", "warranty_expiry", "return_deadline", "status", "notes",
}


def _serialize_receipt(r: Receipt) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "product_id": str(r.product_id) if r.product_id else None,
        "merchant_name": r.merchant_name,
        "merchant_gstin": r.merchant_gstin,
        "invoice_number": r.invoice_number,
        "purchase_date": r.purchase_date.isoformat() if r.purchase_date else None,
        "currency": r.currency,
        "subtotal": str(r.subtotal) if r.subtotal is not None else None,
        "tax_total": str(r.tax_total) if r.tax_total is not None else None,
        "total_amount": str(r.total_amount) if r.total_amount is not None else None,
        "category": r.category,
        "payment_method": r.payment_method,
        "serial_number": r.serial_number,
        "warranty_expiry": r.warranty_expiry.isoformat() if r.warranty_expiry else None,
        "return_deadline": r.return_deadline.isoformat() if r.return_deadline else None,
        "notes": r.notes,
        "is_verified": r.is_verified,
        "needs_review": r.needs_review,
        "is_duplicate": r.is_duplicate,
        "overall_confidence": r.overall_confidence,
        "status": r.status,
        "sync_version": r.sync_version,
        "updated_at": r.updated_at.isoformat(),
        "deleted_at": r.deleted_at.isoformat() if r.deleted_at else None,
    }


def _serialize_product(p: Product) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "purchase_receipt_id": str(p.purchase_receipt_id) if p.purchase_receipt_id else None,
        "name": p.name,
        "brand": p.brand,
        "model_number": p.model_number,
        "serial_number": p.serial_number,
        "category": p.category,
        "purchase_date": p.purchase_date.isoformat() if p.purchase_date else None,
        "purchase_price": str(p.purchase_price) if p.purchase_price is not None else None,
        "currency": p.currency,
        "merchant_name": p.merchant_name,
        "warranty_months": p.warranty_months,
        "warranty_expiry": p.warranty_expiry.isoformat() if p.warranty_expiry else None,
        "return_deadline": p.return_deadline.isoformat() if p.return_deadline else None,
        "status": p.status,
        "notes": p.notes,
        "total_repair_cost": str(p.total_repair_cost),
        "sync_version": p.sync_version,
        "updated_at": p.updated_at.isoformat(),
        "deleted_at": p.deleted_at.isoformat() if p.deleted_at else None,
    }


def _coerce_value(key: str, val: Any) -> Any:
    if val is None or val == "":
        return None
    if key in ("purchase_date", "warranty_expiry", "return_deadline"):
        return date.fromisoformat(str(val)[:10])
    if key in ("subtotal", "tax_total", "total_amount", "purchase_price"):
        d = Decimal(str(val))
        if d < 0 or d > Decimal("999999999.99"):
            raise ValueError(f"Invalid amount for {key}")
        return d.quantize(Decimal("0.01"))
    if key == "warranty_months":
        n = int(val)
        if not (0 <= n <= 240):
            raise ValueError("Invalid warranty_months")
        return n
    if key == "status" and val not in ("active", "in_repair", "sold", "replaced", "discarded"):
        raise ValueError("Invalid product status")
    if key == "currency":
        s = str(val).strip().upper()
        if len(s) != 3 or not s.isalpha():
            raise ValueError("Invalid currency")
        return s
    if key == "is_verified":
        return bool(val)
    return str(val)[:2000] if isinstance(val, str) else val


@router.get("/pull")
async def sync_pull(
    since: datetime | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    r_stmt = select(Receipt).where(Receipt.user_id == user.id)
    p_stmt = select(Product).where(Product.user_id == user.id)
    if since is not None:
        r_stmt = r_stmt.where(Receipt.updated_at >= since)
        p_stmt = p_stmt.where(Product.updated_at >= since)
    receipts = list((await db.execute(r_stmt.order_by(asc(Receipt.updated_at)).limit(limit))).scalars())
    products = list((await db.execute(p_stmt.order_by(asc(Product.updated_at)).limit(limit))).scalars())
    unresolved = list(
        (
            await db.execute(
                select(SyncConflict).where(
                    SyncConflict.user_id == user.id,
                    SyncConflict.resolution.is_(None),
                )
            )
        ).scalars()
    )
    return {
        "server_time": datetime.now(UTC).isoformat(),
        "receipts": [_serialize_receipt(r) for r in receipts],
        "products": [_serialize_product(p) for p in products],
        "unresolved_conflicts": [SyncConflictOut.model_validate(c).model_dump(mode="json") for c in unresolved],
    }


@router.post("/push")
async def sync_push(
    body: SyncPushRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Apply offline mutations with optimistic concurrency. Conflicts are never silently overwritten."""
    applied: list[str] = []
    conflicts: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []

    for m in body.mutations:
        if m.entity_type == "receipt":
            res = await db.execute(
                select(Receipt).where(Receipt.id == m.entity_id, Receipt.user_id == user.id)
            )
            rec = res.scalar_one_or_none()
            if rec is None:
                rejected.append({"client_mutation_id": m.client_mutation_id, "reason": "Receipt not found on server"})
                continue
            if m.base_version is not None and m.base_version != rec.sync_version:
                conflict = SyncConflict(
                    user_id=user.id,
                    entity_type="receipt",
                    entity_id=rec.id,
                    base_version=m.base_version,
                    server_version=rec.sync_version,
                    client_payload=m.payload,
                    server_snapshot=_serialize_receipt(rec),
                )
                db.add(conflict)
                await db.flush()
                db.add(
                    Notification(
                        user_id=user.id,
                        kind="sync_conflict",
                        severity="warning",
                        title="Sync conflict requires review",
                        message=f"Receipt '{rec.merchant_name or rec.original_filename}' was edited both offline and on another device.",
                        entity_type="receipt",
                        entity_id=rec.id,
                        dedup_key=f"conflict:{conflict.id}",
                    )
                )
                conflicts.append(SyncConflictOut.model_validate(conflict).model_dump(mode="json"))
                continue

            if m.operation == "delete":
                rec.deleted_at = datetime.now(UTC)
            else:
                try:
                    for k, v in m.payload.items():
                        if k in _RECEIPT_MUTABLE:
                            setattr(rec, k, _coerce_value(k, v))
                except (ValueError, ArithmeticError) as exc:
                    rejected.append({"client_mutation_id": m.client_mutation_id, "reason": str(exc)})
                    continue
            rec.sync_version += 1
            applied.append(m.client_mutation_id)

        elif m.entity_type == "product":
            res = await db.execute(
                select(Product).where(Product.id == m.entity_id, Product.user_id == user.id)
            )
            prod = res.scalar_one_or_none()
            if prod is None:
                if m.operation == "upsert" and m.payload.get("name"):
                    prod = Product(
                        id=m.entity_id,
                        user_id=user.id,
                        name=str(m.payload["name"])[:200],
                        category=str(m.payload.get("category") or "Electronics")[:64],
                        currency=str(m.payload.get("currency") or user.default_currency)[:3],
                    )
                    for k, v in m.payload.items():
                        if k in _PRODUCT_MUTABLE:
                            setattr(prod, k, _coerce_value(k, v))
                    db.add(prod)
                    applied.append(m.client_mutation_id)
                else:
                    rejected.append({"client_mutation_id": m.client_mutation_id, "reason": "Product not found"})
                continue

            if m.base_version is not None and m.base_version != prod.sync_version:
                conflict = SyncConflict(
                    user_id=user.id,
                    entity_type="product",
                    entity_id=prod.id,
                    base_version=m.base_version,
                    server_version=prod.sync_version,
                    client_payload=m.payload,
                    server_snapshot=_serialize_product(prod),
                )
                db.add(conflict)
                await db.flush()
                conflicts.append(SyncConflictOut.model_validate(conflict).model_dump(mode="json"))
                continue

            if m.operation == "delete":
                prod.deleted_at = datetime.now(UTC)
            else:
                for k, v in m.payload.items():
                    if k in _PRODUCT_MUTABLE:
                        setattr(prod, k, _coerce_value(k, v))
            prod.sync_version += 1
            applied.append(m.client_mutation_id)

    await db.commit()
    return {
        "applied": applied,
        "conflicts": conflicts,
        "rejected": rejected,
        "server_time": datetime.now(UTC).isoformat(),
    }


@router.get("/conflicts", response_model=list[SyncConflictOut])
async def list_conflicts(
    include_resolved: bool = Query(False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    filters = [SyncConflict.user_id == user.id]
    if not include_resolved:
        filters.append(SyncConflict.resolution.is_(None))
    res = await db.execute(select(SyncConflict).where(*filters).order_by(SyncConflict.created_at.desc()))
    return list(res.scalars())


@router.post("/conflicts/{conflict_id}/resolve", response_model=SyncConflictOut)
async def resolve_conflict(
    conflict_id: uuid.UUID,
    body: SyncResolveRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(SyncConflict).where(SyncConflict.id == conflict_id, SyncConflict.user_id == user.id)
    )
    conflict = res.scalar_one_or_none()
    if conflict is None:
        raise HTTPException(status_code=404, detail="Conflict not found.")

    if body.resolution in ("keep_client", "merged"):
        payload = body.merged_payload if body.resolution == "merged" and body.merged_payload else conflict.client_payload
        if conflict.entity_type == "receipt":
            rec = (await db.execute(select(Receipt).where(Receipt.id == conflict.entity_id, Receipt.user_id == user.id))).scalar_one_or_none()
            if rec:
                for k, v in payload.items():
                    if k in _RECEIPT_MUTABLE:
                        setattr(rec, k, _coerce_value(k, v))
                rec.sync_version += 1
        elif conflict.entity_type == "product":
            prod = (await db.execute(select(Product).where(Product.id == conflict.entity_id, Product.user_id == user.id))).scalar_one_or_none()
            if prod:
                for k, v in payload.items():
                    if k in _PRODUCT_MUTABLE:
                        setattr(prod, k, _coerce_value(k, v))
                prod.sync_version += 1

    conflict.resolution = body.resolution
    conflict.resolved_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(conflict)
    return conflict
