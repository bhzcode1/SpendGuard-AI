"""End-to-end document intelligence orchestrator with caching & multi-signal duplicate detection."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.ai.extractor import ExtractionResult, _parse_date, _to_decimal, extract_tier0
from app.ai.gst import validate_gstin
from app.ai.llm_adapter import escalate_to_llm
from app.ai.ocr import extract_text_from_document
from app.config import get_settings


def normalize_text_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass
class PipelineOutput:
    raw_text: str
    text_sha256: str
    processing_method: str
    processing_ms: int
    page_count: int
    ocr_confidence: float
    extraction: ExtractionResult
    quality_warnings: list[str] = field(default_factory=list)
    llm_tokens_used: int = 0
    llm_cost_usd: float = 0.0
    cache_hit: bool = False


def merge_llm_into_extraction(tier0: ExtractionResult, llm_data: dict[str, Any]) -> ExtractionResult:
    """Conservatively fill missing or low-confidence fields from validated Tier 2 LLM output."""
    str_fields = ("merchant_name", "invoice_number", "currency", "category", "payment_method", "serial_number")
    for f in str_fields:
        llm_val = llm_data.get(f)
        if not llm_val or not isinstance(llm_val, str):
            continue
        cur_val = getattr(tier0, f)
        cur_conf = tier0.provenance.get(f, {}).get("confidence", 0.0)
        if cur_val is None or cur_conf < 0.72:
            setattr(tier0, f, llm_val.strip())
            tier0.provenance[f] = {
                "value": llm_val.strip(),
                "confidence": 0.84,
                "source": "llm",
                "evidence_snippet": None,
                "needs_review": False,
            }

    if llm_data.get("merchant_gstin") and tier0.merchant_gstin is None:
        g = str(llm_data["merchant_gstin"]).strip().upper()
        if len(g) == 15:
            tier0.merchant_gstin = g
            tier0.gstin_valid = validate_gstin(g)
            tier0.provenance["merchant_gstin"] = {
                "value": g,
                "confidence": 0.88 if tier0.gstin_valid else 0.55,
                "source": "llm",
                "evidence_snippet": None,
                "needs_review": not tier0.gstin_valid,
            }

    if llm_data.get("purchase_date") and tier0.purchase_date is None:
        pd = _parse_date(str(llm_data["purchase_date"]))
        if pd:
            tier0.purchase_date = pd
            tier0.provenance["purchase_date"] = {
                "value": pd.isoformat(),
                "confidence": 0.83,
                "source": "llm",
                "evidence_snippet": None,
                "needs_review": False,
            }

    for num_f in ("subtotal", "tax_total", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"):
        if llm_data.get(num_f) is not None and getattr(tier0, num_f) is None:
            d = _to_decimal(str(llm_data[num_f]))
            if d is not None:
                setattr(tier0, num_f, d)
                tier0.provenance[num_f] = {
                    "value": str(d),
                    "confidence": 0.82,
                    "source": "llm",
                    "evidence_snippet": None,
                    "needs_review": False,
                }

    if isinstance(llm_data.get("warranty_months"), int) and tier0.warranty_months is None:
        wm = llm_data["warranty_months"]
        if 1 <= wm <= 120:
            tier0.warranty_months = wm
            tier0.provenance["warranty_months"] = {
                "value": wm, "confidence": 0.80, "source": "llm", "evidence_snippet": None, "needs_review": False
            }

    if isinstance(llm_data.get("return_window_days"), int) and tier0.return_window_days is None:
        rw = llm_data["return_window_days"]
        if 1 <= rw <= 180:
            tier0.return_window_days = rw
            tier0.provenance["return_window_days"] = {
                "value": rw, "confidence": 0.80, "source": "llm", "evidence_snippet": None, "needs_review": False
            }

    tier0.overall_confidence = min(0.95, max(tier0.overall_confidence, 0.80))
    tier0.needs_review = tier0.total_amount is None or tier0.purchase_date is None
    return tier0


async def run_document_pipeline(
    data: bytes,
    mime_type: str,
    *,
    default_currency: str = "INR",
    cached_llm_payload: dict[str, Any] | None = None,
    optimize: bool = True,
) -> PipelineOutput:
    """Execute the full tiered document intelligence pipeline."""
    settings = get_settings()
    t0 = time.perf_counter()

    ocr_res = extract_text_from_document(
        data,
        mime_type,
        lang=settings.ocr_language,
        max_dimension=settings.ocr_max_dimension,
        max_pages=settings.ocr_pdf_max_pages,
        optimize_images=optimize,
    )
    text_hash = normalize_text_hash(ocr_res.text)
    extraction = extract_tier0(
        ocr_res.text,
        ocr_confidence=ocr_res.mean_confidence,
        default_currency=default_currency,
    )

    tokens_used = 0
    cost_usd = 0.0
    cache_hit = False

    if extraction.overall_confidence < settings.ai_escalation_confidence_threshold and ocr_res.text.strip():
        if cached_llm_payload is not None:
            extraction = merge_llm_into_extraction(extraction, cached_llm_payload)
            cache_hit = True
        elif settings.llm_provider != "none" and settings.llm_api_key:
            llm_resp = await escalate_to_llm(ocr_res.text)
            tokens_used = llm_resp.tokens_used
            cost_usd = llm_resp.cost_usd
            if llm_resp.data:
                extraction = merge_llm_into_extraction(extraction, llm_resp.data)
            elif llm_resp.error:
                ocr_res.warnings.append(llm_resp.error)

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return PipelineOutput(
        raw_text=ocr_res.text,
        text_sha256=text_hash,
        processing_method=ocr_res.method + ("+llm_cache" if cache_hit else ("+llm" if tokens_used else "")),
        processing_ms=elapsed_ms,
        page_count=ocr_res.page_count,
        ocr_confidence=ocr_res.mean_confidence,
        extraction=extraction,
        quality_warnings=ocr_res.warnings,
        llm_tokens_used=tokens_used,
        llm_cost_usd=cost_usd,
        cache_hit=cache_hit,
    )


def compute_duplicate_reason(
    *,
    file_sha256: str,
    text_sha256: str,
    merchant: str | None,
    invoice_number: str | None,
    purchase_date: Any,
    total_amount: Decimal | None,
    candidate_sha256: str,
    candidate_text_sha256: str | None,
    candidate_merchant: str | None,
    candidate_invoice_number: str | None,
    candidate_date: Any,
    candidate_total: Decimal | None,
) -> str | None:
    """Multi-signal deterministic duplicate detection (never silently discards)."""
    if file_sha256 == candidate_sha256:
        return "Exact duplicate file (identical SHA-256 checksum)"
    if text_sha256 and candidate_text_sha256 and text_sha256 == candidate_text_sha256:
        return "Duplicate document content (identical extracted text)"
    if (
        invoice_number
        and candidate_invoice_number
        and invoice_number.strip().lower() == candidate_invoice_number.strip().lower()
        and (
            (merchant and candidate_merchant and merchant.lower() == candidate_merchant.lower())
            or (total_amount is not None and candidate_total is not None and abs(total_amount - candidate_total) <= Decimal("1.00"))
        )
    ):
        return f"Matching invoice number '{invoice_number}'"
    if (
        merchant
        and candidate_merchant
        and merchant.lower() == candidate_merchant.lower()
        and purchase_date is not None
        and candidate_date == purchase_date
        and total_amount is not None
        and candidate_total is not None
        and abs(total_amount - candidate_total) <= Decimal("0.50")
    ):
        return "Same merchant, purchase date, and total amount"
    return None
