"""Personal Purchase Intelligence & Analytics API."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm_adapter import check_ai_provider_health
from app.database import get_db
from app.deps import get_current_user
from app.models import Product, ProductEvent, Receipt, User
from app.schemas import IntelligenceQueryRequest, IntelligenceQueryResponse
from app.services.intelligence import answer_purchase_question

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


@router.get("/ai-status")
async def get_ai_status(user: User = Depends(get_current_user)) -> dict[str, Any]:
    _ = user
    return await check_ai_provider_health()


@router.get("/ownership-cost")
async def get_ownership_cost(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return factual Total Cost of Ownership (TCO) breakdown for every tracked product."""
    today = date.today()
    prods = list(
        (
            await db.execute(
                select(Product)
                .where(Product.user_id == user.id, Product.deleted_at.is_(None))
                .order_by(desc(Product.purchase_price).nullslast(), desc(Product.created_at))
            )
        ).scalars()
    )
    # Single grouped queries (zero N+1)
    doc_counts = dict(
        (
            await db.execute(
                select(Receipt.product_id, func.count(Receipt.id))
                .where(
                    Receipt.user_id == user.id,
                    Receipt.product_id.is_not(None),
                    Receipt.deleted_at.is_(None),
                )
                .group_by(Receipt.product_id)
            )
        ).all()
    )
    ev_counts = dict(
        (
            await db.execute(
                select(ProductEvent.product_id, func.count(ProductEvent.id))
                .where(ProductEvent.user_id == user.id)
                .group_by(ProductEvent.product_id)
            )
        ).all()
    )

    items: list[dict[str, Any]] = []
    portfolio_purchase = Decimal("0.00")
    portfolio_repairs = Decimal("0.00")

    for p in prods:
        price = p.purchase_price or Decimal("0.00")
        repairs = p.total_repair_cost or Decimal("0.00")
        tco = price + repairs
        portfolio_purchase += price
        portfolio_repairs += repairs

        ownership_days = max(0, (today - p.purchase_date).days) if p.purchase_date else None
        ownership_months = round(ownership_days / 30.44, 1) if ownership_days is not None else None
        cost_per_month = (
            round(float(tco) / max(1.0, ownership_months), 2)
            if ownership_months is not None and tco > 0
            else None
        )
        repair_ratio = (
            round(float(repairs / price) * 100.0, 1)
            if price > 0
            else None
        )
        warranty_days_left = (p.warranty_expiry - today).days if p.warranty_expiry else None
        items.append(
            {
                "product_id": str(p.id),
                "name": p.name,
                "brand": p.brand,
                "category": p.category,
                "currency": p.currency,
                "purchase_date": p.purchase_date.isoformat() if p.purchase_date else None,
                "purchase_price": float(price),
                "total_repair_cost": float(repairs),
                "total_cost_of_ownership": float(tco),
                "ownership_days": ownership_days,
                "ownership_months": ownership_months,
                "cost_per_month": cost_per_month,
                "repair_ratio_pct": repair_ratio,
                "warranty_expiry": p.warranty_expiry.isoformat() if p.warranty_expiry else None,
                "warranty_days_left": warranty_days_left,
                "linked_documents": int(doc_counts.get(p.id, 0)),
                "lifecycle_events": int(ev_counts.get(p.id, 0)),
            }
        )

    return {
        "currency": user.default_currency,
        "portfolio": {
            "product_count": len(items),
            "total_purchase_value": float(portfolio_purchase),
            "total_repair_spend": float(portfolio_repairs),
            "total_cost_of_ownership": float(portfolio_purchase + portfolio_repairs),
        },
        "products": items,
    }


@router.post("/ask", response_model=IntelligenceQueryResponse)
async def ask_spendguard(
    body: IntelligenceQueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await answer_purchase_question(db, user.id, body.question, default_currency=user.default_currency)


@router.get("/analytics")
async def get_analytics(
    months: int = Query(12, ge=1, le=36),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    today = date.today()
    cutoff = today - timedelta(days=months * 31)

    res = await db.execute(
        select(Receipt)
        .where(Receipt.user_id == user.id, Receipt.deleted_at.is_(None))
        .order_by(desc(Receipt.purchase_date).nullslast())
    )
    receipts = list(res.scalars())

    prod_count = int(
        (
            await db.execute(
                select(func.count(Product.id)).where(Product.user_id == user.id, Product.deleted_at.is_(None))
            )
        ).scalar()
        or 0
    )

    total_spend = Decimal("0.00")
    total_tax = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    review_count = 0
    duplicate_count = 0
    verified_count = 0
    active_warranties = 0
    expiring_warranties_30d = 0
    upcoming_returns_14d = 0
    total_tokens = 0
    total_llm_cost = Decimal("0.00")
    latencies: list[int] = []

    by_category: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    by_merchant: dict[str, dict[str, Any]] = {}
    by_month: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))

    for r in receipts:
        if r.needs_review:
            review_count += 1
        if r.is_duplicate:
            duplicate_count += 1
        if r.is_verified:
            verified_count += 1
        total_tokens += r.llm_tokens_used or 0
        total_llm_cost += r.llm_cost_usd or Decimal("0")
        if r.processing_ms is not None:
            latencies.append(r.processing_ms)

        # Exclude flagged duplicates from spending, tax, and warranty KPI totals
        if r.is_duplicate:
            continue

        if r.warranty_expiry and r.warranty_expiry >= today:
            active_warranties += 1
            if (r.warranty_expiry - today).days <= 30:
                expiring_warranties_30d += 1
        if r.return_deadline and r.return_deadline >= today and (r.return_deadline - today).days <= 14:
            upcoming_returns_14d += 1

        amt = r.total_amount or Decimal("0.00")
        total_spend += amt
        total_tax += r.tax_total or Decimal("0.00")
        total_cgst += r.cgst_amount or Decimal("0.00")
        total_sgst += r.sgst_amount or Decimal("0.00")
        total_igst += r.igst_amount or Decimal("0.00")

        by_category[r.category or "Other"] += amt
        m_name = r.merchant_name or "Unknown"
        if m_name not in by_merchant:
            by_merchant[m_name] = {"merchant": m_name, "amount": Decimal("0.00"), "count": 0}
        by_merchant[m_name]["amount"] += amt
        by_merchant[m_name]["count"] += 1

        if r.purchase_date and r.purchase_date >= cutoff:
            key = f"{r.purchase_date.year}-{r.purchase_date.month:02d}"
            by_month[key] += amt

    avg_latency_ms = round(sum(latencies) / len(latencies), 1) if latencies else 0.0

    return {
        "currency": user.default_currency,
        "summary": {
            "total_receipts": len(receipts),
            "total_products": prod_count,
            "total_spend": float(total_spend),
            "total_tax": float(total_tax),
            "cgst_total": float(total_cgst),
            "sgst_total": float(total_sgst),
            "igst_total": float(total_igst),
            "needs_review_count": review_count,
            "duplicate_count": duplicate_count,
            "verified_count": verified_count,
            "active_warranties": active_warranties,
            "expiring_warranties_30d": expiring_warranties_30d,
            "upcoming_returns_14d": upcoming_returns_14d,
        },
        "ai_efficiency": {
            "avg_processing_ms": avg_latency_ms,
            "total_llm_tokens": total_tokens,
            "total_llm_cost_usd": float(total_llm_cost),
            "tier0_only_ratio": round(
                sum(1 for r in receipts if (r.llm_tokens_used or 0) == 0) / len(receipts), 3
            ) if receipts else 1.0,
        },
        "by_category": sorted(
            [{"category": k, "amount": float(v)} for k, v in by_category.items()],
            key=lambda x: x["amount"],
            reverse=True,
        ),
        "by_merchant": sorted(
            [
                {"merchant": v["merchant"], "amount": float(v["amount"]), "count": v["count"]}
                for v in by_merchant.values()
            ],
            key=lambda x: x["amount"],
            reverse=True,
        )[:12],
        "monthly_trend": [
            {"month": k, "amount": float(v)} for k, v in sorted(by_month.items())
        ],
    }


@router.get("/alerts")
async def get_upcoming_alerts(
    warranty_days: int = Query(60, ge=1, le=365),
    return_days: int = Query(30, ge=1, le=180),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    today = date.today()
    w_res = await db.execute(
        select(Receipt)
        .where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.warranty_expiry.is_not(None),
            Receipt.warranty_expiry >= today,
            Receipt.warranty_expiry <= today + timedelta(days=warranty_days),
        )
        .order_by(Receipt.warranty_expiry.asc())
    )
    ret_res = await db.execute(
        select(Receipt)
        .where(
            Receipt.user_id == user.id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.return_deadline.is_not(None),
            Receipt.return_deadline >= today,
            Receipt.return_deadline <= today + timedelta(days=return_days),
        )
        .order_by(Receipt.return_deadline.asc())
    )
    dup_res = await db.execute(
        select(Receipt)
        .where(Receipt.user_id == user.id, Receipt.deleted_at.is_(None), Receipt.is_duplicate.is_(True))
        .order_by(desc(Receipt.created_at))
        .limit(20)
    )
    return {
        "warranties_expiring": [
            {
                "id": str(r.id),
                "merchant_name": r.merchant_name or r.original_filename,
                "warranty_expiry": r.warranty_expiry.isoformat(),
                "days_left": (r.warranty_expiry - today).days,
                "total_amount": float(r.total_amount) if r.total_amount is not None else None,
                "currency": r.currency,
            }
            for r in w_res.scalars()
        ],
        "returns_expiring": [
            {
                "id": str(r.id),
                "merchant_name": r.merchant_name or r.original_filename,
                "return_deadline": r.return_deadline.isoformat(),
                "days_left": (r.return_deadline - today).days,
                "total_amount": float(r.total_amount) if r.total_amount is not None else None,
                "currency": r.currency,
            }
            for r in ret_res.scalars()
        ],
        "duplicates": [
            {
                "id": str(r.id),
                "duplicate_of_id": str(r.duplicate_of_id) if r.duplicate_of_id else None,
                "merchant_name": r.merchant_name or r.original_filename,
                "reason": r.duplicate_reason,
                "total_amount": float(r.total_amount) if r.total_amount is not None else None,
                "currency": r.currency,
            }
            for r in dup_res.scalars()
        ],
    }
