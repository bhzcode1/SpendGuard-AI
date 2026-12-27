"""Receipts & invoices API: secure upload, batch processing, search/filter, original download, verify & IMAP import."""

from __future__ import annotations

import contextlib
import csv
import imaplib
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.gst import validate_gstin
from app.config import get_settings
from app.database import get_db
from app.deps import client_ip, get_current_user, write_audit
from app.jobs import enqueue_job
from app.models import Receipt, ReceiptItem, User
from app.schemas import (
    ImapImportRequest,
    PaginatedReceiptsOut,
    ReceiptDetailOut,
    ReceiptSummaryOut,
    ReceiptUpdateRequest,
)
from app.security import sha256_bytes
from app.services.receipt_processor import process_receipt_by_id
from app.storage import (
    ALLOWED_MIME_TYPES,
    StorageError,
    detect_mime_from_bytes,
    get_storage,
    sanitize_filename,
)

router = APIRouter(prefix="/receipts", tags=["receipts"])


async def _get_user_receipt(
    db: AsyncSession, user_id: uuid.UUID, receipt_id: uuid.UUID, with_items: bool = False
) -> Receipt:
    stmt = select(Receipt).where(
        Receipt.id == receipt_id,
        Receipt.user_id == user_id,
        Receipt.deleted_at.is_(None),
    )
    if with_items:
        stmt = stmt.options(selectinload(Receipt.items))
    res = await db.execute(stmt)
    receipt = res.scalar_one_or_none()
    if receipt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")
    return receipt


async def _store_and_create_receipt(
    db: AsyncSession,
    user: User,
    raw_bytes: bytes,
    filename: str,
    *,
    doc_type: str = "purchase",
    product_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    process_sync: bool = True,
    ip: str | None = None,
) -> Receipt:
    settings = get_settings()
    if len(raw_bytes) > settings.storage_max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.storage_max_upload_bytes // (1024 * 1024)} MB.",
        )

    # Idempotency check (safe retry for offline upload queue)
    if idempotency_key:
        existing_res = await db.execute(
            select(Receipt)
            .options(selectinload(Receipt.items))
            .where(Receipt.user_id == user.id, Receipt.idempotency_key == idempotency_key, Receipt.deleted_at.is_(None))
        )
        existing = existing_res.scalar_one_or_none()
        if existing is not None:
            return existing

    try:
        mime_type = detect_mime_from_bytes(raw_bytes, filename)
    except StorageError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    ext = ALLOWED_MIME_TYPES.get(mime_type, ".bin")
    safe_name = sanitize_filename(filename)
    file_hash = sha256_bytes(raw_bytes)
    storage_key = get_storage().save(user.id, raw_bytes, ext)

    receipt = Receipt(
        user_id=user.id,
        product_id=product_id,
        idempotency_key=idempotency_key,
        file_sha256=file_hash,
        storage_key=storage_key,
        original_filename=safe_name,
        mime_type=mime_type,
        file_size=len(raw_bytes),
        status="uploaded",
        doc_type=doc_type,
        currency=user.default_currency,
    )
    from sqlalchemy.exc import IntegrityError

    try:
        async with db.begin_nested():
            db.add(receipt)
            await db.flush()
    except IntegrityError:
        # Concurrent duplicate upload with same idempotency_key — clean orphan blob & return winner
        get_storage().delete(storage_key)
        if idempotency_key:
            existing_res = await db.execute(
                select(Receipt)
                .options(selectinload(Receipt.items))
                .where(Receipt.user_id == user.id, Receipt.idempotency_key == idempotency_key, Receipt.deleted_at.is_(None))
            )
            existing = existing_res.scalar_one_or_none()
            if existing is not None:
                return existing
        raise

    await write_audit(
        db, "receipt.uploaded", user_id=user.id, entity_type="receipt", entity_id=receipt.id,
        ip=ip, metadata={"mime_type": mime_type, "size": len(raw_bytes)},
    )

    if process_sync:
        import contextlib

        await db.commit()
        # process_receipt_by_id already persisted status="failed", error_message, and needs_review=True
        with contextlib.suppress(Exception):
            await process_receipt_by_id(db, receipt.id)
    else:
        await enqueue_job(
            db,
            "process_receipt",
            {"receipt_id": str(receipt.id)},
            user_id=user.id,
            idempotency_key=f"process:{receipt.id}",
        )
        await db.commit()

    return await _get_user_receipt(db, user.id, receipt.id, with_items=True)


async def _read_upload_bounded(upload: UploadFile) -> bytes:
    """Read uploaded bytes in chunks, aborting immediately if max size is exceeded."""
    limit = get_settings().storage_max_upload_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds maximum size of {limit // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("", response_model=ReceiptDetailOut, status_code=status.HTTP_201_CREATED)
async def upload_receipt(
    request: Request,
    file: UploadFile = File(...),
    doc_type: Literal["purchase", "repair", "service", "warranty", "refund"] = Form("purchase"),
    product_id: uuid.UUID | None = Form(None),
    idempotency_key: str | None = Form(None),
    async_mode: bool = Form(False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    raw_bytes = await _read_upload_bounded(file)
    return await _store_and_create_receipt(
        db,
        user,
        raw_bytes,
        file.filename or "receipt",
        doc_type=doc_type,
        product_id=product_id,
        idempotency_key=idempotency_key,
        process_sync=not async_mode,
        ip=client_ip(request),
    )


@router.post("/batch", response_model=list[ReceiptDetailOut], status_code=status.HTTP_201_CREATED)
async def batch_upload_receipts(
    request: Request,
    files: list[UploadFile] = File(...),
    async_mode: bool = Form(True),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 files per batch.")
    results: list[Receipt] = []
    for f in files:
        raw = await _read_upload_bounded(f)
        rec = await _store_and_create_receipt(
            db, user, raw, f.filename or "receipt",
            process_sync=not async_mode, ip=client_ip(request),
        )
        results.append(rec)
    return results


@router.get("", response_model=PaginatedReceiptsOut)
async def list_receipts(
    q: str | None = Query(None, max_length=200),
    category: str | None = None,
    merchant: str | None = None,
    doc_type: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    needs_review: bool | None = None,
    is_duplicate: bool | None = None,
    has_gst: bool | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    sort_by: Literal["created_at", "purchase_date", "total_amount", "merchant_name", "overall_confidence"] = "purchase_date",
    sort_dir: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    filters = [Receipt.user_id == user.id, Receipt.deleted_at.is_(None)]
    if q and q.strip():
        q_clean = q.strip()
        term = f"%{q_clean}%"
        item_match = select(ReceiptItem.receipt_id).where(
            or_(ReceiptItem.description.ilike(term), ReceiptItem.serial_number.ilike(term))
        )
        search_clauses = [
            Receipt.merchant_name.ilike(term),
            Receipt.invoice_number.ilike(term),
            Receipt.merchant_gstin.ilike(term),
            Receipt.serial_number.ilike(term),
            Receipt.category.ilike(term),
            Receipt.original_filename.ilike(term),
            Receipt.notes.ilike(term),
            Receipt.id.in_(item_match),
        ]
        if db.bind and db.bind.dialect.name == "postgresql":
            # Matches exact GIN index expression from migration a9f2c4e710b3
            fts_expr = func.to_tsvector(
                "english",
                func.coalesce(Receipt.merchant_name, "")
                + " "
                + func.coalesce(Receipt.invoice_number, "")
                + " "
                + func.coalesce(Receipt.category, "")
                + " "
                + func.coalesce(Receipt.serial_number, "")
                + " "
                + func.coalesce(Receipt.raw_text, ""),
            )
            search_clauses.append(fts_expr.op("@@")(func.plainto_tsquery("english", q_clean)))
        else:
            search_clauses.append(Receipt.raw_text.ilike(term))
        filters.append(or_(*search_clauses))
    if category:
        filters.append(Receipt.category == category)
    if merchant:
        filters.append(Receipt.merchant_name.ilike(f"%{merchant.strip()}%"))
    if doc_type:
        filters.append(Receipt.doc_type == doc_type)
    if status_filter:
        filters.append(Receipt.status == status_filter)
    if needs_review is not None:
        filters.append(Receipt.needs_review.is_(needs_review))
    if is_duplicate is not None:
        filters.append(Receipt.is_duplicate.is_(is_duplicate))
    if has_gst is True:
        filters.append(or_(Receipt.merchant_gstin.is_not(None), Receipt.tax_total > 0))
    if date_from:
        filters.append(Receipt.purchase_date >= date_from)
    if date_to:
        filters.append(Receipt.purchase_date <= date_to)
    if min_amount is not None:
        filters.append(Receipt.total_amount >= min_amount)
    if max_amount is not None:
        filters.append(Receipt.total_amount <= max_amount)

    total = int((await db.execute(select(func.count(Receipt.id)).where(*filters))).scalar() or 0)
    col = getattr(Receipt, sort_by)
    order_expr = desc(col).nullslast() if sort_dir == "desc" else asc(col).nullslast()
    stmt = (
        select(Receipt)
        .where(*filters)
        .order_by(order_expr, desc(Receipt.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = [ReceiptSummaryOut.model_validate(r) for r in (await db.execute(stmt)).scalars()]
    return PaginatedReceiptsOut(items=items, total=total, page=page, page_size=page_size)


def _csv_safe(value: object) -> str:
    """Prevent CSV formula injection in Excel/Google Sheets exports."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/export/csv")
async def export_receipts_csv(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Receipt)
        .where(Receipt.user_id == user.id, Receipt.deleted_at.is_(None))
        .order_by(desc(Receipt.purchase_date).nullslast())
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "ID", "Date", "Merchant", "GSTIN", "Invoice No", "Category", "Type",
        "Currency", "Subtotal", "CGST", "SGST", "IGST", "Tax Total", "Total",
        "Payment Method", "Serial Number", "Warranty Expiry", "Return Deadline", "Verified",
    ])
    for r in res.scalars():
        writer.writerow([
            str(r.id), r.purchase_date or "", _csv_safe(r.merchant_name), _csv_safe(r.merchant_gstin),
            _csv_safe(r.invoice_number), _csv_safe(r.category), _csv_safe(r.doc_type), _csv_safe(r.currency),
            r.subtotal or "", r.cgst_amount or "", r.sgst_amount or "", r.igst_amount or "",
            r.tax_total or "", r.total_amount or "", _csv_safe(r.payment_method),
            _csv_safe(r.serial_number), r.warranty_expiry or "", r.return_deadline or "",
            "yes" if r.is_verified else "no",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="spendguard-receipts.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{receipt_id}", response_model=ReceiptDetailOut)
async def get_receipt(
    receipt_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _get_user_receipt(db, user.id, receipt_id, with_items=True)


@router.get("/{receipt_id}/file")
async def download_receipt_file(
    receipt_id: uuid.UUID,
    inline: bool = Query(False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_user_receipt(db, user.id, receipt_id)
    try:
        blob = get_storage().read(receipt.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Original document file missing.") from exc

    disposition = "inline" if inline and receipt.mime_type.startswith(("image/", "application/pdf")) else "attachment"
    return Response(
        content=blob,
        media_type=receipt.mime_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{sanitize_filename(receipt.original_filename)}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.patch("/{receipt_id}", response_model=ReceiptDetailOut)
async def update_receipt(
    receipt_id: uuid.UUID,
    body: ReceiptUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_user_receipt(db, user.id, receipt_id, with_items=True)

    if body.base_version is not None and body.base_version != receipt.sync_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Version conflict detected. Please refresh or resolve the conflict.",
                "server_version": receipt.sync_version,
            },
        )

    updates = body.model_dump(exclude_unset=True, exclude={"base_version", "items"})
    prov = dict(receipt.field_provenance or {})

    for field_name, val in updates.items():
        if field_name == "merchant_gstin" and val:
            val = val.strip().upper()
            receipt.gstin_valid = validate_gstin(val)
        setattr(receipt, field_name, val)
        if field_name not in ("is_verified", "notes", "tags", "product_id"):
            prov[field_name] = {
                "value": val.isoformat() if hasattr(val, "isoformat") else (str(val) if isinstance(val, Decimal) else val),
                "confidence": 1.0,
                "source": "user_verified",
                "evidence_snippet": None,
                "needs_review": False,
            }

    if body.items is not None:
        receipt.items.clear()
        await db.flush()
        for idx, item in enumerate(body.items):
            receipt.items.append(ReceiptItem(line_index=idx, **item.model_dump()))

    if body.is_verified is True:
        receipt.needs_review = False
        receipt.overall_confidence = 1.0

    receipt.field_provenance = prov
    receipt.sync_version += 1
    await write_audit(
        db, "receipt.updated", user_id=user.id, entity_type="receipt", entity_id=receipt.id,
        ip=client_ip(request), metadata={"fields": list(updates.keys()), "verified": body.is_verified},
    )
    await db.commit()
    return await _get_user_receipt(db, user.id, receipt.id, with_items=True)


@router.post("/{receipt_id}/reprocess", response_model=ReceiptDetailOut)
async def reprocess_receipt(
    receipt_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_user_receipt(db, user.id, receipt_id)
    await process_receipt_by_id(db, receipt_id)
    return await _get_user_receipt(db, user.id, receipt_id, with_items=True)


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_receipt(
    receipt_id: uuid.UUID,
    request: Request,
    permanent: bool = Query(False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_user_receipt(db, user.id, receipt_id)
    if permanent:
        storage_key = receipt.storage_key
        await db.delete(receipt)
        await write_audit(db, "receipt.deleted_permanent", user_id=user.id, entity_type="receipt", entity_id=receipt_id, ip=client_ip(request))
        await db.commit()
        get_storage().delete(storage_key)
    else:
        receipt.deleted_at = datetime.now(UTC)
        receipt.sync_version += 1
        await write_audit(db, "receipt.deleted", user_id=user.id, entity_type="receipt", entity_id=receipt_id, ip=client_ip(request))
        await db.commit()


@router.post("/import/imap", response_model=dict)
async def import_email_receipts(
    body: ImapImportRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Authorized user-initiated IMAP email receipt import with strict host allowlist (SSRF defense)."""
    settings = get_settings()
    if body.host.strip().lower() not in settings.imap_allowed_host_set:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"IMAP host not permitted. Allowed hosts: {', '.join(sorted(settings.imap_allowed_host_set))}",
        )
    imported_ids: list[str] = []
    try:
        conn = imaplib.IMAP4_SSL(body.host, body.port, timeout=15)
        try:
            conn.login(body.username, body.password)
            conn.select(body.folder, readonly=True)
            _typ, data = conn.search(None, '(OR (SUBJECT "invoice") (SUBJECT "receipt"))')
            msg_nums = (data[0].split() if data and data[0] else [])[-body.max_messages:]
            for num in msg_nums:
                _t, msg_data = conn.fetch(num, "(RFC822)")
                if not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                raw_eml = msg_data[0][1]
                rec = await _store_and_create_receipt(
                    db,
                    user,
                    raw_eml,
                    f"email-{num.decode(errors='ignore')}.eml",
                    idempotency_key=f"imap:{body.host}:{sha256_bytes(raw_eml)[:24]}",
                    process_sync=True,
                    ip=client_ip(request),
                )
                imported_ids.append(str(rec.id))
        finally:
            with contextlib.suppress(Exception):
                conn.logout()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"IMAP import failed: {type(exc).__name__}",
        ) from exc
    return {"imported_count": len(imported_ids), "receipt_ids": imported_ids}
