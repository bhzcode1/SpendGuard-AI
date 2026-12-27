"""End-to-end document intelligence orchestrator with evidence grounding, caching & duplicate detection."""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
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


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _find_evidence_snippet(raw_text: str, candidate: str, *, numeric: bool = False) -> str | None:
    """Verify whether an LLM-suggested field value actually appears in the OCR text.

    Returns a short verbatim evidence snippet when grounded, or None if unverified.
    """
    if not raw_text or not candidate:
        return None
    needle = candidate.strip()
    if not needle:
        return None

    low_text = raw_text.lower()
    low_needle = needle.lower()
    idx = low_text.find(low_needle)
    if idx >= 0:
        start = max(0, idx - 24)
        end = min(len(raw_text), idx + len(needle) + 24)
        return " ".join(raw_text[start:end].split())[:140]

    if numeric:
        # Match formatted numbers e.g. "24990.00" vs "24,990.00" or "24,990"
        target_digits = _digits_only(needle.rstrip("0").rstrip(".") if "." in needle else needle)
        if len(target_digits) >= 2:
            for line in raw_text.splitlines():
                if target_digits in _digits_only(line):
                    return " ".join(line.split())[:140]
    else:
        # Match multi-word merchant names loosely when punctuation/spacing differs
        tokens = [t for t in re.findall(r"[a-z0-9]+", low_needle) if len(t) >= 3]
        if tokens and all(t in low_text for t in tokens):
            first = low_text.find(tokens[0])
            start = max(0, first - 16)
            end = min(len(raw_text), first + 80)
            return " ".join(raw_text[start:end].split())[:140]

    return None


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
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_raw_payload: dict[str, Any] | None = None
    cache_hit: bool = False


def merge_llm_into_extraction(
    tier0: ExtractionResult,
    llm_data: dict[str, Any],
    *,
    raw_text: str = "",
) -> ExtractionResult:
    """Conservatively fill missing/uncertain fields from validated Tier 2 LLM output.

    Every LLM suggestion is checked against `raw_text` for verbatim/numeric evidence:
    - Grounded values earn ~0.82–0.86 confidence and store their evidence snippet.
    - Ungrounded values are capped at 0.50 confidence, flagged `needs_review=True`, and emit a warning.
    - AI outputs NEVER mark `is_verified=True`.
    """
    ungrounded_fields: list[str] = []

    str_fields = ("merchant_name", "invoice_number", "currency", "category", "payment_method", "serial_number")
    for f in str_fields:
        llm_val = llm_data.get(f)
        if not llm_val or not isinstance(llm_val, str):
            continue
        cur_val = getattr(tier0, f)
        cur_conf = tier0.provenance.get(f, {}).get("confidence", 0.0)
        if cur_val is not None and cur_conf >= 0.72:
            continue
        clean_val = llm_val.strip()
        # Category and currency are derived classifications (not verbatim OCR strings)
        if f in ("category", "currency"):
            setattr(tier0, f, clean_val)
            tier0.provenance[f] = {
                "value": clean_val,
                "confidence": 0.78,
                "source": "llm",
                "evidence_snippet": None,
                "needs_review": False,
            }
            continue
        snippet = _find_evidence_snippet(raw_text, clean_val, numeric=(f in ("invoice_number", "serial_number"))) if raw_text else None
        grounded = snippet is not None
        conf = 0.83 if grounded else 0.50
        if not grounded:
            ungrounded_fields.append(f)
        setattr(tier0, f, clean_val)
        tier0.provenance[f] = {
            "value": clean_val,
            "confidence": conf,
            "source": "llm",
            "evidence_snippet": snippet,
            "needs_review": not grounded,
        }

    if llm_data.get("merchant_gstin") and tier0.merchant_gstin is None:
        g = str(llm_data["merchant_gstin"]).strip().upper()
        if len(g) == 15:
            is_valid = validate_gstin(g)
            snippet = _find_evidence_snippet(raw_text, g, numeric=False) if raw_text else None
            grounded = snippet is not None
            tier0.merchant_gstin = g
            tier0.gstin_valid = is_valid
            ok = is_valid and grounded
            if not grounded:
                ungrounded_fields.append("merchant_gstin")
            tier0.provenance["merchant_gstin"] = {
                "value": g,
                "confidence": 0.88 if ok else (0.58 if is_valid else 0.45),
                "source": "llm",
                "evidence_snippet": snippet,
                "needs_review": not ok,
            }

    if llm_data.get("purchase_date") and tier0.purchase_date is None:
        pd = _parse_date(str(llm_data["purchase_date"]))
        if pd and pd <= date.today() + timedelta(days=1):
            snippet = (
                _find_evidence_snippet(raw_text, pd.isoformat(), numeric=True)
                or _find_evidence_snippet(raw_text, pd.strftime("%d/%m/%Y"), numeric=True)
                or _find_evidence_snippet(raw_text, str(pd.year), numeric=True)
            ) if raw_text else None
            grounded = snippet is not None
            if not grounded:
                ungrounded_fields.append("purchase_date")
            tier0.purchase_date = pd
            tier0.provenance["purchase_date"] = {
                "value": pd.isoformat(),
                "confidence": 0.82 if grounded else 0.50,
                "source": "llm",
                "evidence_snippet": snippet,
                "needs_review": not grounded,
            }

    for num_f in ("subtotal", "tax_total", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"):
        if llm_data.get(num_f) is not None and getattr(tier0, num_f) is None:
            d = _to_decimal(str(llm_data[num_f]))
            if d is not None:
                snippet = _find_evidence_snippet(raw_text, str(d), numeric=True) if raw_text else None
                grounded = snippet is not None
                if not grounded:
                    ungrounded_fields.append(num_f)
                setattr(tier0, num_f, d)
                tier0.provenance[num_f] = {
                    "value": str(d),
                    "confidence": 0.82 if grounded else 0.48,
                    "source": "llm",
                    "evidence_snippet": snippet,
                    "needs_review": not grounded,
                }

    if isinstance(llm_data.get("warranty_months"), int) and tier0.warranty_months is None:
        wm = llm_data["warranty_months"]
        if 1 <= wm <= 120:
            snippet = _find_evidence_snippet(raw_text, "warranty", numeric=False) if raw_text else None
            grounded = snippet is not None
            if not grounded:
                ungrounded_fields.append("warranty_months")
            tier0.warranty_months = wm
            tier0.provenance["warranty_months"] = {
                "value": wm,
                "confidence": 0.80 if grounded else 0.45,
                "source": "llm",
                "evidence_snippet": snippet,
                "needs_review": not grounded,
            }

    if isinstance(llm_data.get("return_window_days"), int) and tier0.return_window_days is None:
        rw = llm_data["return_window_days"]
        if 1 <= rw <= 180:
            snippet = (
                _find_evidence_snippet(raw_text, "return", numeric=False)
                or _find_evidence_snippet(raw_text, "replacement", numeric=False)
            ) if raw_text else None
            grounded = snippet is not None
            if not grounded:
                ungrounded_fields.append("return_window_days")
            tier0.return_window_days = rw
            tier0.provenance["return_window_days"] = {
                "value": rw,
                "confidence": 0.80 if grounded else 0.45,
                "source": "llm",
                "evidence_snippet": snippet,
                "needs_review": not grounded,
            }

    for uf in ungrounded_fields:
        tier0.validation_issues.append(
            {
                "field": uf,
                "severity": "warning",
                "message": f"AI-suggested '{uf.replace('_', ' ')}' could not be verified directly in document text; manual review required.",
            }
        )

    if ungrounded_fields:
        tier0.overall_confidence = min(tier0.overall_confidence if tier0.overall_confidence > 0 else 0.65, 0.68)
        tier0.needs_review = True
    else:
        tier0.overall_confidence = min(0.92, max(tier0.overall_confidence, 0.78))
        tier0.needs_review = tier0.total_amount is None or tier0.purchase_date is None
    return tier0


def _should_escalate_to_llm(settings) -> bool:
    """Allow local Ollama without API key; require API key for cloud providers."""
    if settings.llm_provider == "ollama":
        return True
    if settings.llm_provider in ("openai_compatible", "gemini"):
        return bool(settings.llm_api_key)
    return False


_TRACKED_LLM_FIELDS = (
    "merchant_name", "merchant_gstin", "invoice_number", "purchase_date",
    "currency", "subtotal", "tax_total", "cgst_amount", "sgst_amount",
    "igst_amount", "total_amount", "category", "payment_method",
    "serial_number", "warranty_months", "return_window_days",
)


def compute_missing_fields(extraction: ExtractionResult) -> list[str]:
    """Return ONLY fields missing or below review threshold for minimal targeted prompts."""
    missing: list[str] = []
    for f in _TRACKED_LLM_FIELDS:
        val = getattr(extraction, f, None)
        conf = extraction.provenance.get(f, {}).get("confidence", 0.0)
        if val is None or conf < 0.72:
            missing.append(f)
    return missing


def enrich_provenance_metadata(extraction: ExtractionResult, source_document: str) -> None:
    """Attach source_document and explicit verification_status to every extracted field."""
    for _name, meta in extraction.provenance.items():
        meta.setdefault("source_document", source_document)
        src = meta.get("source", "ocr_rule")
        if src == "user_verified":
            meta["verification_status"] = "verified"
        elif meta.get("needs_review"):
            meta["verification_status"] = "needs_review" if meta.get("evidence_snippet") else "ungrounded"
        elif src == "llm" and meta.get("evidence_snippet"):
            meta["verification_status"] = "ai_grounded"
        else:
            meta["verification_status"] = "extracted"


async def run_document_pipeline(
    data: bytes,
    mime_type: str,
    *,
    default_currency: str = "INR",
    cached_llm_payload: dict[str, Any] | None = None,
    source_document: str = "uploaded_document",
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
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_raw_payload: dict[str, Any] | None = None

    if extraction.overall_confidence < settings.ai_escalation_confidence_threshold and ocr_res.text.strip():
        missing_fields = compute_missing_fields(extraction)
        if cached_llm_payload is not None:
            extraction = merge_llm_into_extraction(extraction, cached_llm_payload, raw_text=ocr_res.text)
            cache_hit = True
            llm_raw_payload = cached_llm_payload
        elif _should_escalate_to_llm(settings) and missing_fields:
            llm_resp = await escalate_to_llm(ocr_res.text, missing_fields=missing_fields)
            tokens_used = llm_resp.tokens_used
            cost_usd = llm_resp.cost_usd
            llm_provider = llm_resp.provider
            llm_model = llm_resp.model
            if llm_resp.data:
                llm_raw_payload = llm_resp.data
                extraction = merge_llm_into_extraction(extraction, llm_resp.data, raw_text=ocr_res.text)
            elif llm_resp.error:
                ocr_res.warnings.append(llm_resp.error)

    enrich_provenance_metadata(extraction, source_document)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    suffix = "+llm_cache" if cache_hit else (f"+{llm_provider}" if llm_raw_payload and llm_provider else "")
    method = ocr_res.method + suffix
    from app.observability import metrics

    metrics.record_pipeline_run(
        method=method,
        latency_ms=float(elapsed_ms),
        cache_hit=cache_hit,
    )
    return PipelineOutput(
        raw_text=ocr_res.text,
        text_sha256=text_hash,
        processing_method=method,
        processing_ms=elapsed_ms,
        page_count=ocr_res.page_count,
        ocr_confidence=ocr_res.mean_confidence,
        extraction=extraction,
        quality_warnings=ocr_res.warnings,
        llm_tokens_used=tokens_used,
        llm_cost_usd=cost_usd,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_raw_payload=llm_raw_payload,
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
