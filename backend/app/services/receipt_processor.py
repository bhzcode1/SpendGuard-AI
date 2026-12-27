"""Receipt processing service: runs AI pipeline, caches extractions, checks duplicates, persists items & creates alerts."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import and_, delete, func, or_, select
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
                    ExtractionCache.schema_version == "v2",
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
            source_document=f"{receipt.original_filename} ({receipt.file_sha256[:12]})",
            optimize=True,
        )

        # Persist flat validated LLM payload in SAVEPOINT (never roll back outer receipt transaction)
        if cached_llm_payload is None and output.llm_raw_payload:
            try:
                async with db.begin_nested():
                    db.add(
                        ExtractionCache(
                            text_sha256=output.text_sha256,
                            schema_version="v2",
                            tier="tier2_llm",
                            payload=output.llm_raw_payload,
                            tokens_saved=output.llm_tokens_used,
                        )
                    )
                    await db.flush()
            except IntegrityError:
                pass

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

        # Multi-signal duplicate check via targeted SQL query (tenant isolated, avoids blind full scan)
        dup_preds = [Receipt.file_sha256 == receipt.file_sha256]
        if output.text_sha256:
            dup_preds.append(Receipt.text_sha256 == output.text_sha256)
        if receipt.invoice_number:
            dup_preds.append(func.lower(Receipt.invoice_number) == receipt.invoice_number.strip().lower())
        if receipt.merchant_name and receipt.purchase_date is not None:
            dup_preds.append(
                and_(
                    func.lower(Receipt.merchant_name) == receipt.merchant_name.strip().lower(),
                    Receipt.purchase_date == receipt.purchase_date,
                )
            )
        dup_candidates_res = await db.execute(
            select(Receipt)
            .where(
                Receipt.user_id == receipt.user_id,
                Receipt.id != receipt.id,
                Receipt.deleted_at.is_(None),
                or_(*dup_preds),
            )
            .order_by(Receipt.created_at.asc())
            .limit(25)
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
    """Scan upcoming warranties and return deadlines without N+1 queries."""
    from datetime import date, timedelta

    from app.models import Product

    today = date.today()
    prefs = user.notification_prefs or {}
    warranty_days = sorted(prefs.get("warranty_alert_days", [30, 7]), reverse=True)
    return_days = sorted(prefs.get("return_alert_days", [7, 2]), reverse=True)
    max_w = max(warranty_days) if warranty_days else 30
    max_r = max(return_days) if return_days else 7
    w_cutoff = today + timedelta(days=max_w)
    r_cutoff = today + timedelta(days=max_r)

    # Single query to load all existing dedup keys (eliminates N+1 per-row SELECTs)
    existing_keys = set(
        (
            await db.execute(
                select(Notification.dedup_key).where(
                    Notification.user_id == user.id,
                    Notification.dedup_key.is_not(None),
                )
            )
        ).scalars()
    )
    created = 0

    def _emit(kind: str, sev: str, title: str, msg: str, etype: str, eid: uuid.UUID, key: str) -> None:
        nonlocal created
        if key in existing_keys:
            return
        existing_keys.add(key)
        db.add(
            Notification(
                user_id=user.id,
                kind=kind,
                severity=sev,
                title=title,
                message=msg,
                entity_type=etype,
                entity_id=eid,
                dedup_key=key,
            )
        )
        created += 1

    # Receipts with upcoming warranties (SQL-bounded window, excludes duplicates)
    w_res = await db.execute(
        select(Receipt).where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.warranty_expiry.is_not(None),
            Receipt.warranty_expiry >= today,
            Receipt.warranty_expiry <= w_cutoff,
        )
    )
    for r in w_res.scalars():
        days_left = (r.warranty_expiry - today).days
        sev = "critical" if days_left <= 7 else "warning"
        key = f"warranty:receipt:{r.id}:{r.warranty_expiry.isoformat()}:{'7' if days_left <= 7 else '30'}"
        _emit(
            "warranty_expiring",
            sev,
            f"Warranty expiring in {days_left} day{'s' if days_left != 1 else ''}",
            f"{r.merchant_name or r.original_filename} warranty ends on {r.warranty_expiry.isoformat()}.",
            "receipt",
            r.id,
            key,
        )

    # Receipts with upcoming return deadlines
    ret_res = await db.execute(
        select(Receipt).where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.return_deadline.is_not(None),
            Receipt.return_deadline >= today,
            Receipt.return_deadline <= r_cutoff,
        )
    )
    for r in ret_res.scalars():
        days_left = (r.return_deadline - today).days
        sev = "critical" if days_left <= 2 else "warning"
        key = f"return:receipt:{r.id}:{r.return_deadline.isoformat()}:{'2' if days_left <= 2 else '7'}"
        _emit(
            "return_deadline",
            sev,
            f"Return window closes in {days_left} day{'s' if days_left != 1 else ''}",
            f"Return deadline for {r.merchant_name or r.original_filename} is {r.return_deadline.isoformat()}.",
            "receipt",
            r.id,
            key,
        )

    # Products with upcoming warranties
    p_res = await db.execute(
        select(Product).where(
            Product.user_id == user.id,
            Product.deleted_at.is_(None),
            Product.warranty_expiry.is_not(None),
            Product.warranty_expiry >= today,
            Product.warranty_expiry <= w_cutoff,
        )
    )
    for p in p_res.scalars():
        days_left = (p.warranty_expiry - today).days
        sev = "critical" if days_left <= 7 else "warning"
        key = f"warranty:product:{p.id}:{p.warranty_expiry.isoformat()}:{'7' if days_left <= 7 else '30'}"
        _emit(
            "warranty_expiring",
            sev,
            f"{p.name} warranty ends in {days_left} day{'s' if days_left != 1 else ''}",
            f"Warranty expires on {p.warranty_expiry.isoformat()}. Keep the claim packet ready.",
            "product",
            p.id,
            key,
        )

    if created:
        await db.commit()
    return created
