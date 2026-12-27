"""Receipt processing service: runs AI pipeline, caches extractions, checks duplicates, persists items & creates alerts."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.pipeline import compute_duplicate_reason, run_document_pipeline
from app.models import ExtractionCache, Notification, Receipt, ReceiptItem, User
from app.storage import get_storage


async def process_receipt_by_id(db: AsyncSession, receipt_id: uuid.UUID) -> Receipt:
    """Run the full AI document pipeline on a stored receipt and persist structured intelligence."""
    res = await db.execute(select(Receipt).where(Receipt.id == receipt_id, Receipt.deleted_at.is_(None)))
    receipt = res.scalar_one_or_none()
    if receipt is None:
        raise LookupError(f"Receipt {receipt_id} not found")

    user_res = await db.execute(select(User).where(User.id == receipt.user_id))
    user = user_res.scalar_one_or_none()
    default_currency = user.default_currency if user else "INR"

    receipt.status = "processing"
    await db.commit()

    try:
        data = get_storage().read(receipt.storage_key)

        # Look up cached Tier 2 LLM output if text_sha256 already known
        cached_llm_payload = None
        if receipt.text_sha256:
            c_res = await db.execute(
                select(ExtractionCache).where(
                    ExtractionCache.text_sha256 == receipt.text_sha256,
                    ExtractionCache.tier == "tier2_llm",
                )
            )
            c_row = c_res.scalar_one_or_none()
            if c_row:
                c_row.hit_count += 1
                cached_llm_payload = c_row.payload

        output = await run_document_pipeline(
            data,
            receipt.mime_type,
            default_currency=default_currency,
            cached_llm_payload=cached_llm_payload,
            optimize=True,
        )

        # Secondary cache lookup by newly computed text hash
        if cached_llm_payload is None and output.llm_tokens_used > 0:
            try:
                db.add(
                    ExtractionCache(
                        text_sha256=output.text_sha256,
                        schema_version="v1",
                        tier="tier2_llm",
                        payload=output.extraction.provenance,
                        tokens_saved=output.llm_tokens_used,
                    )
                )
                await db.flush()
            except IntegrityError:
                await db.rollback()

        ext = output.extraction
        receipt.raw_text = output.raw_text
        receipt.text_sha256 = output.text_sha256
        receipt.page_count = output.page_count
        receipt.processing_method = output.processing_method
        receipt.processing_ms = output.processing_ms
        receipt.llm_tokens_used = output.llm_tokens_used
        receipt.llm_cost_usd = Decimal(str(output.llm_cost_usd))
        receipt.quality_warnings = output.quality_warnings

        # Do not overwrite fields already verified by the user
        if not receipt.is_verified:
            receipt.doc_type = ext.doc_type
            receipt.merchant_name = ext.merchant_name
            receipt.merchant_gstin = ext.merchant_gstin
            receipt.gstin_valid = ext.gstin_valid
            receipt.invoice_number = ext.invoice_number
            receipt.purchase_date = ext.purchase_date
            receipt.currency = ext.currency or default_currency
            receipt.subtotal = ext.subtotal
            receipt.discount_amount = ext.discount_amount
            receipt.cgst_amount = ext.cgst_amount
            receipt.sgst_amount = ext.sgst_amount
            receipt.igst_amount = ext.igst_amount
            receipt.cess_amount = ext.cess_amount
            receipt.tax_total = ext.tax_total
            receipt.total_amount = ext.total_amount
            receipt.category = ext.category
            receipt.payment_method = ext.payment_method
            receipt.serial_number = ext.serial_number
            receipt.warranty_months = ext.warranty_months
            receipt.warranty_expiry = ext.warranty_expiry
            receipt.warranty_terms = ext.warranty_terms
            receipt.return_window_days = ext.return_window_days
            receipt.return_deadline = ext.return_deadline
            receipt.return_terms = ext.return_terms
            receipt.field_provenance = ext.provenance
            receipt.validation_issues = ext.validation_issues
            receipt.overall_confidence = ext.overall_confidence
            receipt.needs_review = ext.needs_review or bool(output.quality_warnings)

            # Replace line items idempotently
            await db.execute(delete(ReceiptItem).where(ReceiptItem.receipt_id == receipt.id))
            for idx, item in enumerate(ext.items):
                db.add(
                    ReceiptItem(
                        receipt_id=receipt.id,
                        line_index=idx,
                        description=item["description"],
                        hsn_sac=item.get("hsn_sac"),
                        quantity=Decimal(str(item.get("quantity", 1))),
                        unit_price=Decimal(str(item["unit_price"])) if item.get("unit_price") else None,
                        line_total=Decimal(str(item["line_total"])) if item.get("line_total") else None,
                    )
                )

        # Multi-signal duplicate check across this user's earlier receipts only (tenant isolated)
        dup_candidates_res = await db.execute(
            select(Receipt)
            .where(
                Receipt.user_id == receipt.user_id,
                Receipt.id != receipt.id,
                Receipt.deleted_at.is_(None),
            )
            .order_by(Receipt.created_at.asc())
            .limit(200)
        )
        receipt.is_duplicate = False
        receipt.duplicate_of_id = None
        receipt.duplicate_reason = None
        for cand in dup_candidates_res.scalars():
            reason = compute_duplicate_reason(
                file_sha256=receipt.file_sha256,
                text_sha256=output.text_sha256,
                merchant=receipt.merchant_name,
                invoice_number=receipt.invoice_number,
                purchase_date=receipt.purchase_date,
                total_amount=receipt.total_amount,
                candidate_sha256=cand.file_sha256,
                candidate_text_sha256=cand.text_sha256,
                candidate_merchant=cand.merchant_name,
                candidate_invoice_number=cand.invoice_number,
                candidate_date=cand.purchase_date,
                candidate_total=cand.total_amount,
            )
            if reason:
                receipt.is_duplicate = True
                receipt.duplicate_of_id = cand.id
                receipt.duplicate_reason = reason
                receipt.needs_review = True
                break

        receipt.status = "ready"
        receipt.error_message = None
        receipt.sync_version += 1

        # Create notifications idempotently
        prefs = (user.notification_prefs if user else {}) or {}
        if receipt.is_duplicate and prefs.get("duplicate_alerts", True):
            await _add_notification_once(
                db,
                user_id=receipt.user_id,
                kind="duplicate",
                severity="warning",
                title="Possible duplicate invoice detected",
                message=f"{receipt.merchant_name or receipt.original_filename}: {receipt.duplicate_reason}.",
                entity_type="receipt",
                entity_id=receipt.id,
                dedup_key=f"dup:{receipt.id}",
            )
        elif prefs.get("processing_alerts", True):
            await _add_notification_once(
                db,
                user_id=receipt.user_id,
                kind="processed",
                severity="info",
                title="Receipt processed",
                message=f"{receipt.merchant_name or receipt.original_filename} extracted ({int(receipt.overall_confidence * 100)}% confidence).",
                entity_type="receipt",
                entity_id=receipt.id,
                dedup_key=f"processed:{receipt.id}",
            )

        await db.commit()
        await db.refresh(receipt)
        return receipt
    except Exception as exc:
        receipt.status = "failed"
        receipt.error_message = f"{type(exc).__name__}: {str(exc)[:400]}"
        receipt.needs_review = True
        await db.commit()
        raise


async def _add_notification_once(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: str,
    severity: str,
    title: str,
    message: str,
    entity_type: str,
    entity_id: uuid.UUID,
    dedup_key: str,
) -> None:
    existing = await db.execute(
        select(Notification.id).where(
            Notification.user_id == user_id,
            Notification.dedup_key == dedup_key,
        )
    )
    if existing.scalar_one_or_none() is None:
        db.add(
            Notification(
                user_id=user_id,
                kind=kind,
                severity=severity,
                title=title,
                message=message,
                entity_type=entity_type,
                entity_id=entity_id,
                dedup_key=dedup_key,
            )
        )


async def sync_deadline_notifications(db: AsyncSession, user: User) -> int:
    """Scan warranties and return deadlines for the user and emit non-duplicate reminders."""
    from datetime import date

    from app.models import Product

    today = date.today()
    prefs = user.notification_prefs or {}
    warranty_days = sorted(prefs.get("warranty_alert_days", [30, 7]), reverse=True)
    return_days = sorted(prefs.get("return_alert_days", [7, 2]), reverse=True)
    max_w = max(warranty_days) if warranty_days else 30
    max_r = max(return_days) if return_days else 7
    created = 0

    # Receipts with upcoming warranties
    w_res = await db.execute(
        select(Receipt).where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.warranty_expiry.is_not(None),
        )
    )
    for r in w_res.scalars():
        days_left = (r.warranty_expiry - today).days
        if 0 <= days_left <= max_w:
            sev = "critical" if days_left <= 7 else "warning"
            key = f"warranty:receipt:{r.id}:{r.warranty_expiry.isoformat()}:{'7' if days_left <= 7 else '30'}"
            before = await db.execute(select(Notification.id).where(Notification.user_id == user.id, Notification.dedup_key == key))
            if before.scalar_one_or_none() is None:
                db.add(
                    Notification(
                        user_id=user.id,
                        kind="warranty_expiring",
                        severity=sev,
                        title=f"Warranty expiring in {days_left} day{'s' if days_left != 1 else ''}",
                        message=f"{r.merchant_name or r.original_filename} warranty ends on {r.warranty_expiry.isoformat()}.",
                        entity_type="receipt",
                        entity_id=r.id,
                        dedup_key=key,
                    )
                )
                created += 1

    # Receipts with upcoming return deadlines
    ret_res = await db.execute(
        select(Receipt).where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.return_deadline.is_not(None),
        )
    )
    for r in ret_res.scalars():
        days_left = (r.return_deadline - today).days
        if 0 <= days_left <= max_r:
            sev = "critical" if days_left <= 2 else "warning"
            key = f"return:receipt:{r.id}:{r.return_deadline.isoformat()}:{'2' if days_left <= 2 else '7'}"
            before = await db.execute(select(Notification.id).where(Notification.user_id == user.id, Notification.dedup_key == key))
            if before.scalar_one_or_none() is None:
                db.add(
                    Notification(
                        user_id=user.id,
                        kind="return_deadline",
                        severity=sev,
                        title=f"Return window closes in {days_left} day{'s' if days_left != 1 else ''}",
                        message=f"Return deadline for {r.merchant_name or r.original_filename} is {r.return_deadline.isoformat()}.",
                        entity_type="receipt",
                        entity_id=r.id,
                        dedup_key=key,
                    )
                )
                created += 1

    # Products with upcoming warranties
    p_res = await db.execute(
        select(Product).where(
            Product.user_id == user.id,
            Product.deleted_at.is_(None),
            Product.warranty_expiry.is_not(None),
        )
    )
    for p in p_res.scalars():
        days_left = (p.warranty_expiry - today).days
        if 0 <= days_left <= max_w:
            sev = "critical" if days_left <= 7 else "warning"
            key = f"warranty:product:{p.id}:{p.warranty_expiry.isoformat()}:{'7' if days_left <= 7 else '30'}"
            before = await db.execute(select(Notification.id).where(Notification.user_id == user.id, Notification.dedup_key == key))
            if before.scalar_one_or_none() is None:
                db.add(
                    Notification(
                        user_id=user.id,
                        kind="warranty_expiring",
                        severity=sev,
                        title=f"{p.name} warranty ends in {days_left} day{'s' if days_left != 1 else ''}",
                        message=f"Warranty expires on {p.warranty_expiry.isoformat()}. Keep the claim packet ready.",
                        entity_type="product",
                        entity_id=p.id,
                        dedup_key=key,
                    )
                )
                created += 1

    if created:
        await db.commit()
    return created
