"""SQL-first Personal Purchase Intelligence engine.

Translates natural-language questions into parameterized SQL queries & aggregations with zero
hallucinated numbers, exact invoice/product citations, 0 LLM tokens, and sub-25ms latency.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, ProductEvent, Receipt, ReceiptItem
from app.schemas import IntelligenceCitation, IntelligenceQueryResponse

_KNOWN_CATS = (
    "electronics", "appliances", "repairs & service", "furniture & home",
    "groceries & dining", "apparel & footwear", "travel & transport",
    "health & pharmacy", "software & subscriptions", "other",
)

_STOP_WORDS = {
    "where", "did", "i", "buy", "my", "the", "a", "an", "find", "invoice", "receipt",
    "bill", "for", "show", "all", "purchases", "from", "me", "what", "when", "how",
    "much", "have", "spent", "spend", "on", "this", "year", "month", "last", "which",
    "products", "product", "are", "is", "with", "in", "of", "to", "get", "search",
    "repairing", "repair", "repairs", "cost", "warranty", "warranties", "expiring",
    "soon", "return", "deadline", "deadlines", "duplicate", "duplicates", "list", "give",
}


def _extract_year(q: str) -> int | None:
    if "this year" in q:
        return date.today().year
    if "last year" in q:
        return date.today().year - 1
    m = re.search(r"\b(20\d{2})\b", q)
    return int(m.group(1)) if m else None


def _extract_search_terms(q: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", q.lower())
    return [t for t in tokens if len(t) >= 2 and t not in _STOP_WORDS]


def _fmt_money(amount: Decimal | float | None, currency: str = "INR") -> str:
    if amount is None:
        return f"{currency} 0.00"
    sym = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
    return f"{sym}{float(amount):,.2f}"


async def answer_purchase_question(
    db: AsyncSession,
    user_id: uuid.UUID,
    question: str,
    default_currency: str = "INR",
) -> IntelligenceQueryResponse:
    t0 = time.perf_counter()
    q_low = question.strip().lower()
    today = date.today()
    citations: list[IntelligenceCitation] = []
    data: dict[str, Any] = {}
    intent = "search"
    answer = ""

    # 1. Warranties expiring soon
    if "warrant" in q_low and ("expir" in q_low or "soon" in q_low or "upcoming" in q_low or "which" in q_low or "active" in q_low):
        intent = "warranty_expiring"
        window_days = 90 if "soon" in q_low or "expir" in q_low else 3650
        cutoff = today + timedelta(days=window_days)

        p_res = await db.execute(
            select(Product)
            .where(
                Product.user_id == user_id,
                Product.deleted_at.is_(None),
                Product.warranty_expiry.is_not(None),
                Product.warranty_expiry >= today,
                Product.warranty_expiry <= cutoff,
            )
            .order_by(Product.warranty_expiry.asc())
        )
        prods = list(p_res.scalars())
        r_res = await db.execute(
            select(Receipt)
            .where(
                Receipt.user_id == user_id,
                Receipt.deleted_at.is_(None),
                Receipt.is_duplicate.is_(False),
                Receipt.warranty_expiry.is_not(None),
                Receipt.warranty_expiry >= today,
                Receipt.warranty_expiry <= cutoff,
            )
            .order_by(Receipt.warranty_expiry.asc())
        )
        recs = list(r_res.scalars())
        for p in prods:
            days = (p.warranty_expiry - today).days
            citations.append(
                IntelligenceCitation(
                    entity_type="product",
                    id=p.id,
                    title=p.name,
                    subtitle=f"Warranty ends {p.warranty_expiry.isoformat()} ({days}d left)",
                    date=p.warranty_expiry,
                    amount=p.purchase_price,
                    currency=p.currency,
                )
            )
        for r in recs:
            if any(p.purchase_receipt_id == r.id for p in prods):
                continue
            days = (r.warranty_expiry - today).days
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"Warranty ends {r.warranty_expiry.isoformat()} ({days}d left)",
                    date=r.warranty_expiry,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )
        data = {"count": len(citations), "window_days": window_days}
        if citations:
            lines = [f"• {c.title} — {c.subtitle}" for c in citations[:8]]
            answer = f"Found {len(citations)} item(s) with warranty expiring within {window_days} days:\n" + "\n".join(lines)
        else:
            answer = f"No warranties are documented as expiring within the next {window_days} days."

    # 2. Return deadlines
    elif "return" in q_low and ("deadline" in q_low or "soon" in q_low or "window" in q_low or "upcoming" in q_low or "which" in q_low):
        intent = "return_deadlines"
        r_res = await db.execute(
            select(Receipt)
            .where(
                Receipt.user_id == user_id,
                Receipt.deleted_at.is_(None),
                Receipt.is_duplicate.is_(False),
                Receipt.return_deadline.is_not(None),
                Receipt.return_deadline >= today,
            )
            .order_by(Receipt.return_deadline.asc())
        )
        recs = list(r_res.scalars())
        for r in recs:
            days = (r.return_deadline - today).days
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"Return by {r.return_deadline.isoformat()} ({days}d left)",
                    date=r.return_deadline,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )
        data = {"count": len(citations)}
        answer = (
            f"Found {len(citations)} active return window(s):\n"
            + "\n".join(f"• {c.title} — {c.subtitle}" for c in citations[:8])
            if citations
            else "No upcoming documented return deadlines found."
        )

    # 3. Duplicate purchases / invoices
    elif "duplicate" in q_low:
        intent = "duplicates"
        r_res = await db.execute(
            select(Receipt)
            .where(Receipt.user_id == user_id, Receipt.deleted_at.is_(None), Receipt.is_duplicate.is_(True))
            .order_by(Receipt.created_at.desc())
        )
        recs = list(r_res.scalars())
        for r in recs:
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=r.duplicate_reason or "Flagged duplicate",
                    date=r.purchase_date,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )
        data = {"count": len(citations)}
        answer = (
            f"Found {len(citations)} flagged duplicate invoice(s)."
            if citations
            else "No duplicate invoices are currently flagged."
        )

    # 4. Repair spend query ("How much have I spent repairing...")
    elif "repair" in q_low or "service" in q_low or "maintenance" in q_low:
        intent = "repair_spend"
        raw_terms = _extract_search_terms(q_low)
        _synonyms = {
            "laptop": ["macbook", "notebook", "xps", "thinkpad", "ideapad"],
            "earbuds": ["airpods", "wf-1000", "buds", "headphone"],
            "phone": ["iphone", "galaxy", "pixel", "smartphone"],
            "monitor": ["display", "ultrafine", "4k"],
        }
        terms: list[str] = []
        for t in raw_terms:
            terms.append(t)
            terms.extend(_synonyms.get(t, []))

        prod_q = select(Product).where(Product.user_id == user_id, Product.deleted_at.is_(None))
        if terms:
            linked_prod_ids = select(Receipt.product_id).where(
                Receipt.user_id == user_id,
                Receipt.product_id.is_not(None),
                Receipt.deleted_at.is_(None),
                or_(*[Receipt.raw_text.ilike(f"%{t}%") for t in terms]),
            )
            prod_q = prod_q.where(
                or_(
                    Product.id.in_(linked_prod_ids),
                    *[
                        or_(
                            Product.name.ilike(f"%{t}%"),
                            Product.brand.ilike(f"%{t}%"),
                            Product.model_number.ilike(f"%{t}%"),
                            Product.category.ilike(f"%{t}%"),
                        )
                        for t in terms
                    ],
                )
            )
        prods = list((await db.execute(prod_q)).scalars())
        total_repair = Decimal("0.00")
        for p in prods:
            ev_sum = await db.execute(
                select(func.coalesce(func.sum(ProductEvent.cost), 0)).where(
                    ProductEvent.product_id == p.id,
                    ProductEvent.event_type.in_(("repair", "service")),
                )
            )
            cost = Decimal(str(ev_sum.scalar() or 0))
            total_repair += cost
            citations.append(
                IntelligenceCitation(
                    entity_type="product",
                    id=p.id,
                    title=p.name,
                    subtitle=f"Repair & service total: {_fmt_money(cost, p.currency)}",
                    date=p.purchase_date,
                    amount=cost,
                    currency=p.currency,
                )
            )
        # Also include unlinked repair receipts if no specific product filter matched
        rec_total = Decimal("0.00")
        if not terms:
            r_sum = await db.execute(
                select(func.coalesce(func.sum(Receipt.total_amount), 0)).where(
                    Receipt.user_id == user_id,
                    Receipt.deleted_at.is_(None),
                    Receipt.doc_type.in_(("repair", "service")),
                    Receipt.product_id.is_(None),
                )
            )
            rec_total = Decimal(str(r_sum.scalar() or 0))
            total_repair += rec_total
        data = {"total_repair_cost": float(total_repair), "products_matched": len(prods)}
        if prods:
            answer = (
                f"Total recorded repair & service spend across {len(prods)} matching product(s): "
                f"{_fmt_money(total_repair, default_currency)}."
            )
        elif rec_total > 0:
            answer = f"Total repair & service spend from unlinked invoices: {_fmt_money(total_repair, default_currency)}."
        else:
            answer = "No matching repair or service records found."

    # 5a. GST / Tax summary ("How much GST did I pay this year?")
    elif "gst" in q_low or "tax paid" in q_low or "total tax" in q_low:
        intent = "gst_summary"
        year = _extract_year(q_low)
        stmt = select(Receipt).where(
            Receipt.user_id == user_id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.tax_total.is_not(None),
        )
        if year:
            stmt = stmt.where(Receipt.purchase_date >= date(year, 1, 1), Receipt.purchase_date <= date(year, 12, 31))
        recs = list((await db.execute(stmt.order_by(Receipt.purchase_date.desc()))).scalars())
        tax_sum = sum((r.tax_total or Decimal("0.00") for r in recs), Decimal("0.00"))
        cgst = sum((r.cgst_amount or Decimal("0.00") for r in recs), Decimal("0.00"))
        sgst = sum((r.sgst_amount or Decimal("0.00") for r in recs), Decimal("0.00"))
        igst = sum((r.igst_amount or Decimal("0.00") for r in recs), Decimal("0.00"))
        for r in recs[:10]:
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"GST {_fmt_money(r.tax_total, r.currency)} • {r.purchase_date.isoformat() if r.purchase_date else 'undated'}",
                    date=r.purchase_date,
                    amount=r.tax_total,
                    currency=r.currency,
                )
            )
        period = f" in {year}" if year else ""
        data = {"tax_total": float(tax_sum), "cgst": float(cgst), "sgst": float(sgst), "igst": float(igst), "count": len(recs)}
        answer = (
            f"Recorded GST/tax{period}: {_fmt_money(tax_sum, default_currency)} across {len(recs)} invoice(s) "
            f"(CGST {_fmt_money(cgst, default_currency)}, SGST {_fmt_money(sgst, default_currency)}, IGST {_fmt_money(igst, default_currency)})."
        )

    # 5b. Top merchants ("Show my top merchants" / "Where do I spend the most?")
    elif "top merchant" in q_low or "spend the most" in q_low or "most money" in q_low:
        intent = "top_merchants"
        merchant_expr = func.coalesce(Receipt.merchant_name, "Unknown").label("merchant_label")
        rows = (
            await db.execute(
                select(
                    merchant_expr,
                    func.sum(Receipt.total_amount),
                    func.count(Receipt.id),
                )
                .where(
                    Receipt.user_id == user_id,
                    Receipt.deleted_at.is_(None),
                    Receipt.is_duplicate.is_(False),
                    Receipt.total_amount.is_not(None),
                )
                .group_by(merchant_expr)
                .order_by(func.sum(Receipt.total_amount).desc())
                .limit(6)
            )
        ).all()
        merchants = [{"merchant": m, "total": float(t or 0), "count": int(cnt)} for m, t, cnt in rows]
        data = {"merchants": merchants}
        answer = (
            "Top merchants by non-duplicate spend:\n"
            + "\n".join(f"• {m['merchant']}: {_fmt_money(m['total'], default_currency)} ({m['count']} invoice(s))" for m in merchants)
            if merchants
            else "No purchase records available yet."
        )

    # 5c. Category / total spend aggregation ("How much did I spend on electronics this year?")
    elif "how much" in q_low or ("spend" in q_low or "spent" in q_low or "total" in q_low):
        intent = "spend_aggregate"
        year = _extract_year(q_low)
        matched_cat = next((c for c in _KNOWN_CATS if c.split()[0] in q_low), None)
        stmt = select(Receipt).where(
            Receipt.user_id == user_id,
            Receipt.deleted_at.is_(None),
            Receipt.is_duplicate.is_(False),
            Receipt.total_amount.is_not(None),
        )
        if year:
            stmt = stmt.where(
                Receipt.purchase_date >= date(year, 1, 1),
                Receipt.purchase_date <= date(year, 12, 31),
            )
        elif "this month" in q_low:
            stmt = stmt.where(Receipt.purchase_date >= date(today.year, today.month, 1))
        if matched_cat:
            stmt = stmt.where(Receipt.category.ilike(f"%{matched_cat.split()[0]}%"))
        else:
            terms = [t for t in _extract_search_terms(q_low) if t not in ("total", "spent", "spend", "year", "month")]
            if terms:
                stmt = stmt.where(
                    or_(
                        *[
                            or_(
                                Receipt.merchant_name.ilike(f"%{t}%"),
                                Receipt.category.ilike(f"%{t}%"),
                                Receipt.raw_text.ilike(f"%{t}%"),
                            )
                            for t in terms
                        ]
                    )
                )

        recs = list((await db.execute(stmt.order_by(Receipt.purchase_date.desc()))).scalars())
        total = sum((r.total_amount or Decimal("0.00") for r in recs), Decimal("0.00"))
        tax_sum = sum((r.tax_total or Decimal("0.00") for r in recs), Decimal("0.00"))
        for r in recs[:10]:
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"{r.category} • {r.purchase_date.isoformat() if r.purchase_date else 'undated'}",
                    date=r.purchase_date,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )
        scope = matched_cat.title() if matched_cat else "matching purchases"
        period = f" in {year}" if year else (" this month" if "this month" in q_low else "")
        data = {"total_amount": float(total), "tax_total": float(tax_sum), "count": len(recs), "year": year, "category": matched_cat}
        answer = (
            f"You spent {_fmt_money(total, default_currency)} across {len(recs)} receipt(s) for {scope}{period}"
            + (f" (including {_fmt_money(tax_sum, default_currency)} in recorded tax/GST)." if tax_sum > 0 else ".")
        )

    # 6. Merchant filter ("Show all purchases from Amazon")
    elif "from " in q_low:
        intent = "merchant_filter"
        m_merchant = re.search(r"\bfrom\s+([a-z0-9 .&\-']{2,40})", q_low)
        merchant_q = m_merchant.group(1).strip(" .?!") if m_merchant else ""
        r_res = await db.execute(
            select(Receipt)
            .where(
                Receipt.user_id == user_id,
                Receipt.deleted_at.is_(None),
                Receipt.merchant_name.ilike(f"%{merchant_q}%"),
            )
            .order_by(Receipt.purchase_date.desc())
        )
        recs = list(r_res.scalars())
        total = sum((r.total_amount or Decimal("0.00") for r in recs), Decimal("0.00"))
        for r in recs[:15]:
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"{r.invoice_number or 'No invoice #'} • {r.purchase_date.isoformat() if r.purchase_date else 'undated'}",
                    date=r.purchase_date,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )
        data = {"merchant": merchant_q, "count": len(recs), "total_amount": float(total)}
        answer = (
            f"Found {len(recs)} purchase(s) from '{merchant_q.title()}' totaling {_fmt_money(total, default_currency)}."
            if recs
            else f"No purchases found from '{merchant_q}'."
        )

    # 7. General product/invoice lookup ("Where did I buy my laptop?", "Find invoice for my earbuds")
    else:
        intent = "purchase_lookup"
        terms = _extract_search_terms(q_low)
        if not terms:
            terms = [q_low]

        # Match products first
        prod_conds = [
            or_(
                Product.name.ilike(f"%{t}%"),
                Product.brand.ilike(f"%{t}%"),
                Product.model_number.ilike(f"%{t}%"),
                Product.serial_number.ilike(f"%{t}%"),
                Product.category.ilike(f"%{t}%"),
            )
            for t in terms
        ]
        prods = list(
            (
                await db.execute(
                    select(Product).where(Product.user_id == user_id, Product.deleted_at.is_(None), or_(*prod_conds)).limit(8)
                )
            ).scalars()
        )
        for p in prods:
            citations.append(
                IntelligenceCitation(
                    entity_type="product",
                    id=p.id,
                    title=p.name,
                    subtitle=f"Bought from {p.merchant_name or 'unknown merchant'} on {p.purchase_date.isoformat() if p.purchase_date else 'unknown date'}",
                    date=p.purchase_date,
                    amount=p.purchase_price,
                    currency=p.currency,
                )
            )

        # Match receipts and line items
        rec_conds = [
            or_(
                Receipt.merchant_name.ilike(f"%{t}%"),
                Receipt.invoice_number.ilike(f"%{t}%"),
                Receipt.serial_number.ilike(f"%{t}%"),
                Receipt.category.ilike(f"%{t}%"),
                Receipt.raw_text.ilike(f"%{t}%"),
                Receipt.original_filename.ilike(f"%{t}%"),
            )
            for t in terms
        ]
        item_sub = (
            select(ReceiptItem.receipt_id)
            .where(or_(*[ReceiptItem.description.ilike(f"%{t}%") for t in terms]))
        )
        recs = list(
            (
                await db.execute(
                    select(Receipt)
                    .where(
                        Receipt.user_id == user_id,
                        Receipt.deleted_at.is_(None),
                        or_(or_(*rec_conds), Receipt.id.in_(item_sub)),
                    )
                    .order_by(Receipt.purchase_date.desc())
                    .limit(12)
                )
            ).scalars()
        )
        for r in recs:
            citations.append(
                IntelligenceCitation(
                    entity_type="receipt",
                    id=r.id,
                    title=r.merchant_name or r.original_filename,
                    subtitle=f"{r.invoice_number or 'Invoice'} • {r.purchase_date.isoformat() if r.purchase_date else 'undated'}",
                    date=r.purchase_date,
                    amount=r.total_amount,
                    currency=r.currency,
                )
            )

        data = {"terms": terms, "products": len(prods), "receipts": len(recs)}
        if citations:
            top = citations[0]
            amt_txt = f" for {_fmt_money(top.amount, top.currency)}" if top.amount is not None else ""
            answer = f"Found {len(citations)} matching record(s). Top match: {top.title} ({top.subtitle}){amt_txt}."
        else:
            answer = f"No receipts or products matched '{', '.join(terms)}'."

    latency_ms = int((time.perf_counter() - t0) * 1000)
    return IntelligenceQueryResponse(
        question=question,
        intent=intent,
        answer=answer,
        method="sql_planner",
        latency_ms=latency_ms,
        tokens_used=0,
        data=data,
        citations=citations,
    )
