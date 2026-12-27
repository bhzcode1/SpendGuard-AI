"""Optional Tier 2 cloud LLM escalation adapter with prompt minimization, PII redaction, retries & circuit breaker."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.security import redact_pii

# Approximate token pricing (USD per 1M input/output tokens) for tracking & transparency
_COST_PER_M_TOKENS = {
    "input": 0.15,
    "output": 0.60,
}

_BOILERPLATE_RE = re.compile(
    r"(?:terms\s+and\s+conditions|subject\s+to\s+jurisdiction|computer\s+generated\s+invoice|"
    r"thank\s+you\s+for\s+shopping|please\s+visit\s+again|follow\s+us\s+on).*",
    re.IGNORECASE,
)


def minimize_prompt_text(raw_text: str, max_chars: int = 2400) -> str:
    """Minimize token count while preserving extraction-relevant lines + redacting PII."""
    redacted = redact_pii(raw_text)
    kept: list[str] = []
    seen: set[str] = set()
    for line in redacted.splitlines():
        clean = " ".join(line.split())
        if not clean or len(clean) < 2:
            continue
        if _BOILERPLATE_RE.match(clean):
            continue
        # Deduplicate repeated header/footer lines from multi-page invoices
        if clean in seen:
            continue
        seen.add(clean)
        kept.append(clean)
    compact = "\n".join(kept)
    if len(compact) > max_chars:
        # Preserve top (merchant, invoice, date, GSTIN) + bottom (totals, tax, warranty/return)
        head = compact[: int(max_chars * 0.62)]
        tail = compact[-int(max_chars * 0.35):]
        compact = f"{head}\n...\n{tail}"
    return compact


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


@dataclass
class LLMResponse:
    data: dict[str, Any] | None
    tokens_used: int = 0
    cost_usd: float = 0.0
    error: str | None = None


class _CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_seconds: float = 120.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.failures = 0
        self.open_until = 0.0

    def allow(self) -> bool:
        if self.failures < self.failure_threshold:
            return True
        if time.monotonic() >= self.open_until:
            self.failures = 0
            return True
        return False

    def record_success(self) -> None:
        self.failures = 0

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.open_until = time.monotonic() + self.recovery_seconds


_breaker = _CircuitBreaker()

_SYSTEM_PROMPT = (
    "Extract receipt JSON ONLY. Never invent missing fields; use null if absent. "
    "Keys: merchant_name,merchant_gstin,invoice_number,purchase_date(YYYY-MM-DD),"
    "currency,subtotal,tax_total,cgst_amount,sgst_amount,igst_amount,total_amount,"
    "category,payment_method,serial_number,warranty_months,return_window_days."
)


async def escalate_to_llm(raw_text: str) -> LLMResponse:
    """Call configured cloud LLM (OpenAI-compatible or Gemini) for low-confidence receipts.

    Gracefully returns `LLMResponse(data=None)` when disabled, rate-limited, or circuit-open.
    """
    settings = get_settings()
    if settings.llm_provider == "none" or not settings.llm_api_key:
        return LLMResponse(data=None)
    if not _breaker.allow():
        return LLMResponse(data=None, error="LLM circuit breaker open; fell back to Tier 0.")

    compact_text = minimize_prompt_text(raw_text)
    input_tokens_est = estimate_tokens(_SYSTEM_PROMPT + compact_text)

    for attempt in range(settings.llm_max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
                if settings.llm_provider == "openai_compatible":
                    base = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
                    resp = await client.post(
                        f"{base}/chat/completions",
                        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                        json={
                            "model": settings.llm_model or "gpt-4o-mini",
                            "temperature": 0,
                            "response_format": {"type": "json_object"},
                            "messages": [
                                {"role": "system", "content": _SYSTEM_PROMPT},
                                {"role": "user", "content": compact_text},
                            ],
                        },
                    )
                    resp.raise_for_status()
                    body = resp.json()
                    content = body["choices"][0]["message"]["content"]
                    usage = body.get("usage", {})
                    in_tok = int(usage.get("prompt_tokens", input_tokens_est))
                    out_tok = int(usage.get("completion_tokens", estimate_tokens(content)))
                else:
                    model = settings.llm_model or "gemini-2.0-flash"
                    base = (settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
                    resp = await client.post(
                        f"{base}/models/{model}:generateContent",
                        params={"key": settings.llm_api_key},
                        json={
                            "systemInstruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
                            "contents": [{"parts": [{"text": compact_text}]}],
                            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                        },
                    )
                    resp.raise_for_status()
                    body = resp.json()
                    content = body["candidates"][0]["content"]["parts"][0]["text"]
                    meta = body.get("usageMetadata", {})
                    in_tok = int(meta.get("promptTokenCount", input_tokens_est))
                    out_tok = int(meta.get("candidatesTokenCount", estimate_tokens(content)))

            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError("LLM returned non-object JSON")
            _breaker.record_success()
            cost = (in_tok * _COST_PER_M_TOKENS["input"] + out_tok * _COST_PER_M_TOKENS["output"]) / 1_000_000.0
            return LLMResponse(data=parsed, tokens_used=in_tok + out_tok, cost_usd=round(cost, 6))
        except Exception as exc:
            _breaker.record_failure()
            if attempt < settings.llm_max_retries:
                await asyncio.sleep(0.6 * (2 ** attempt))
                continue
            return LLMResponse(data=None, error=f"LLM escalation failed: {type(exc).__name__}")

    return LLMResponse(data=None)
