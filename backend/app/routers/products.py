"""Product Lifecycle Intelligence API: ownership vault, warranty, repairs, service timeline & claim packet."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.deps import client_ip, get_current_user, write_audit
from app.models import Product, ProductEvent, Receipt, User
from app.schemas import (
    ProductCreateRequest,
    ProductDetailOut,
    ProductEventCreateRequest,
    ProductEventOut,
    ProductOut,
    ProductUpdateRequest,
    ReceiptSummaryOut,
)

router = APIRouter(prefix="/products", tags=["products"])


def _enrich_product(p: Product) -> dict[str, Any]:
    ownership_days: int | None = None
    if p.purchase_date:
        ownership_days = max(0, (date.today() - p.purchase_date).days)

    repair_ratio_pct: float | None = None
    replacement_insight: str | None = None
    if p.purchase_price and p.purchase_price > 0:
        repair_ratio_pct = round(float(p.total_repair_cost / p.purchase_price) * 100.0, 1)
        # Strictly factual, data-derived insight (never invented manufacturer specs)
        if repair_ratio_pct >= 50.0:
            replacement_insight = (
                f"Recorded repair spend is {repair_ratio_pct}% of original purchase price. "
                "Consider comparing future repair quotes against replacement cost."
            )
        elif repair_ratio_pct >= 25.0:
            replacement_insight = (
                f"Recorded repair spend has reached {repair_ratio_pct}% of purchase price."
            )

    return {
        "id": p.id,
        "purchase_receipt_id": p.purchase_receipt_id,
        "name": p.name,
        "brand": p.brand,
        "model_number": p.model_number,
        "serial_number": p.serial_number,
        "category": p.category,
        "purchase_date": p.purchase_date,
        "purchase_price": p.purchase_price,
        "currency": p.currency,
        "merchant_name": p.merchant_name,
        "warranty_months": p.warranty_months,
        "warranty_expiry": p.warranty_expiry,
        "warranty_terms": p.warranty_terms,
        "return_deadline": p.return_deadline,
        "status": p.status,
        "notes": p.notes,
        "total_repair_cost": p.total_repair_cost,
        "ownership_days": ownership_days,
        "repair_ratio_pct": repair_ratio_pct,
        "replacement_insight": replacement_insight,
        "sync_version": p.sync_version,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


async def _get_user_product(db: AsyncSession, user_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    res = await db.execute(
        select(Product)
        .options(selectinload(Product.events), selectinload(Product.receipts))
        .where(Product.id == product_id, Product.user_id == user_id, Product.deleted_at.is_(None))
    )
    prod = res.scalar_one_or_none()
    if prod is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    return prod


async def _recompute_repair_total(db: AsyncSession, product: Product) -> None:
    res = await db.execute(
        select(func.coalesce(func.sum(ProductEvent.cost), 0)).where(
            ProductEvent.product_id == product.id,
            ProductEvent.event_type.in_(("repair", "service")),
        )
    )
    product.total_repair_cost = Decimal(str(res.scalar() or 0)).quantize(Decimal("0.01"))


@router.get("", response_model=list[ProductOut])
async def list_products(
    q: str | None = None,
    category: str | None = None,
    warranty_expiring_days: int | None = Query(None, ge=0, le=730),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    filters = [Product.user_id == user.id, Product.deleted_at.is_(None)]
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(
            Product.name.ilike(term)
            | Product.brand.ilike(term)
            | Product.model_number.ilike(term)
            | Product.serial_number.ilike(term)
        )
    if category:
        filters.append(Product.category == category)
    if warranty_expiring_days is not None:
        from datetime import timedelta

        filters.append(Product.warranty_expiry.is_not(None))
        filters.append(Product.warranty_expiry >= date.today())
        filters.append(Product.warranty_expiry <= date.today() + timedelta(days=warranty_expiring_days))

    res = await db.execute(select(Product).where(*filters).order_by(desc(Product.purchase_date).nullslast(), desc(Product.created_at)))
    return [ProductOut(**_enrich_product(p)) for p in res.scalars()]


@router.post("", response_model=ProductDetailOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    body: ProductCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    data = body.model_dump()
    linked_receipt: Receipt | None = None
    if body.purchase_receipt_id:
        r_res = await db.execute(
            select(Receipt).where(
                Receipt.id == body.purchase_receipt_id,
                Receipt.user_id == user.id,
                Receipt.deleted_at.is_(None),
            )
        )
        linked_receipt = r_res.scalar_one_or_none()
        if linked_receipt is None:
            raise HTTPException(status_code=404, detail="Linked receipt not found.")
        # Auto-fill missing product fields from linked invoice (never invent)
        data["purchase_date"] = data["purchase_date"] or linked_receipt.purchase_date
        data["purchase_price"] = data["purchase_price"] or linked_receipt.total_amount
        data["merchant_name"] = data["merchant_name"] or linked_receipt.merchant_name
        data["serial_number"] = data["serial_number"] or linked_receipt.serial_number
        data["warranty_months"] = data["warranty_months"] or linked_receipt.warranty_months
        data["warranty_expiry"] = data["warranty_expiry"] or linked_receipt.warranty_expiry
        data["warranty_terms"] = data["warranty_terms"] or linked_receipt.warranty_terms
        data["return_deadline"] = data["return_deadline"] or linked_receipt.return_deadline
        data["currency"] = linked_receipt.currency or data["currency"]

    prod = Product(user_id=user.id, **{k: v for k, v in data.items() if v is not None or k != "id"})
    db.add(prod)
    await db.flush()

    if linked_receipt is not None:
        linked_receipt.product_id = prod.id
        linked_receipt.sync_version += 1

    if prod.purchase_date:
        db.add(
            ProductEvent(
                user_id=user.id,
                product_id=prod.id,
                receipt_id=linked_receipt.id if linked_receipt else None,
                event_type="purchase",
                event_date=prod.purchase_date,
                title=f"Purchased {prod.name}",
                provider_name=prod.merchant_name,
                cost=prod.purchase_price,
                currency=prod.currency,
            )
        )

    await write_audit(db, "product.created", user_id=user.id, entity_type="product", entity_id=prod.id, ip=client_ip(request))
    await db.commit()
    full = await _get_user_product(db, user.id, prod.id)
    return ProductDetailOut(
        **_enrich_product(full),
        events=[ProductEventOut.model_validate(e) for e in full.events],
        linked_receipts=[ReceiptSummaryOut.model_validate(r) for r in full.receipts if r.deleted_at is None],
    )


@router.get("/{product_id}", response_model=ProductDetailOut)
async def get_product(
    product_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prod = await _get_user_product(db, user.id, product_id)
    return ProductDetailOut(
        **_enrich_product(prod),
        events=[ProductEventOut.model_validate(e) for e in prod.events],
        linked_receipts=[ReceiptSummaryOut.model_validate(r) for r in prod.receipts if r.deleted_at is None],
    )


@router.patch("/{product_id}", response_model=ProductDetailOut)
async def update_product(
    product_id: uuid.UUID,
    body: ProductUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prod = await _get_user_product(db, user.id, product_id)
    if body.base_version is not None and body.base_version != prod.sync_version:
        raise HTTPException(status_code=409, detail="Product version conflict.")
    for k, v in body.model_dump(exclude_unset=True, exclude={"base_version"}).items():
        setattr(prod, k, v)
    prod.sync_version += 1
    await db.commit()
    full = await _get_user_product(db, user.id, prod.id)
    return ProductDetailOut(
        **_enrich_product(full),
        events=[ProductEventOut.model_validate(e) for e in full.events],
        linked_receipts=[ReceiptSummaryOut.model_validate(r) for r in full.receipts if r.deleted_at is None],
    )


@router.post("/{product_id}/events", response_model=ProductEventOut, status_code=status.HTTP_201_CREATED)
async def add_product_event(
    product_id: uuid.UUID,
    body: ProductEventCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prod = await _get_user_product(db, user.id, product_id)
    if body.receipt_id:
        r_res = await db.execute(
            select(Receipt).where(Receipt.id == body.receipt_id, Receipt.user_id == user.id, Receipt.deleted_at.is_(None))
        )
        rec = r_res.scalar_one_or_none()
        if rec is None:
            raise HTTPException(status_code=404, detail="Linked receipt not found.")
        rec.product_id = prod.id
        rec.sync_version += 1

    ev = ProductEvent(
        user_id=user.id,
        product_id=prod.id,
        **body.model_dump(),
    )
    db.add(ev)
    await db.flush()
    await _recompute_repair_total(db, prod)
    prod.sync_version += 1
    await db.commit()
    await db.refresh(ev)
    return ev


@router.delete("/{product_id}/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product_event(
    product_id: uuid.UUID,
    event_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prod = await _get_user_product(db, user.id, product_id)
    ev_res = await db.execute(
        select(ProductEvent).where(ProductEvent.id == event_id, ProductEvent.product_id == prod.id, ProductEvent.user_id == user.id)
    )
    ev = ev_res.scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=404, detail="Lifecycle event not found.")
    await db.delete(ev)
    await db.flush()
    await _recompute_repair_total(db, prod)
    prod.sync_version += 1
    await db.commit()


@router.get("/{product_id}/claim-packet")
async def get_warranty_claim_packet(
    product_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Bundle all ownership proof, invoices, serial number, warranty terms, and service logs for claims."""
    prod = await _get_user_product(db, user.id, product_id)
    today = date.today()
    warranty_status = "unknown"
    if prod.warranty_expiry:
        warranty_status = "active" if prod.warranty_expiry >= today else "expired"

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "product": _enrich_product(prod),
        "warranty_status": warranty_status,
        "documents": [
            {
                "receipt_id": str(r.id),
                "doc_type": r.doc_type,
                "filename": r.original_filename,
                "merchant_name": r.merchant_name,
                "merchant_gstin": r.merchant_gstin,
                "invoice_number": r.invoice_number,
                "purchase_date": r.purchase_date.isoformat() if r.purchase_date else None,
                "total_amount": str(r.total_amount) if r.total_amount is not None else None,
                "currency": r.currency,
                "sha256_integrity": r.file_sha256,
                "download_url": f"/api/v1/receipts/{r.id}/file",
            }
            for r in prod.receipts
            if r.deleted_at is None
        ],
        "service_and_repair_history": [
            {
                "event_type": e.event_type,
                "date": e.event_date.isoformat(),
                "title": e.title,
                "provider": e.provider_name,
                "cost": str(e.cost) if e.cost is not None else None,
                "notes": e.notes,
            }
            for e in prod.events
        ],
    }


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prod = await _get_user_product(db, user.id, product_id)
    prod.deleted_at = datetime.now(UTC)
    prod.sync_version += 1
    await write_audit(db, "product.deleted", user_id=user.id, entity_type="product", entity_id=prod.id, ip=client_ip(request))
    await db.commit()
