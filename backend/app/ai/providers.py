"""Modular Tier 2 LLM provider abstraction: Ollama (local), OpenAI-compatible, and Gemini.

All providers share:
- Strict Pydantic JSON output validation (rejects negative amounts, bogus dates, bad types)
- Markdown code-fence stripping for small local models
- Timeouts, retries with exponential backoff, and graceful fallback
- Zero API key requirement for local Ollama
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, field_validator

from app.config import Settings, get_settings

SYSTEM_PROMPT = (
    "Extract receipt JSON ONLY. Never invent missing fields; use null if absent. "
    "Keys: merchant_name,merchant_gstin,invoice_number,purchase_date(YYYY-MM-DD),"
    "currency,subtotal,tax_total,cgst_amount,sgst_amount,igst_amount,total_amount,"
    "category,payment_method,serial_number,warranty_months,return_window_days."
)


def build_extraction_prompt(missing_fields: list[str] | None = None) -> str:
    """Build a minimal prompt asking ONLY for missing/uncertain fields when provided."""
    if not missing_fields:
        return SYSTEM_PROMPT
    keys = ",".join(sorted(set(missing_fields)))
    return f"Extract receipt JSON ONLY (null if absent). Keys: {keys}."

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)


def _clean_decimal_str(v: Any) -> str | None:
    if v is None or v == "":
        return None
    raw = str(v).replace(",", "").strip()
    for sym in ("₹", "$", "€", "£", "INR", "Rs.", "Rs", "USD", "EUR", "GBP"):
        raw = raw.replace(sym, "").strip()
    try:
        d = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    if d < 0 or d > Decimal("999999999.99"):
        return None
    return str(d.quantize(Decimal("0.01")))


class StructuredReceiptPayload(BaseModel):
    """Strict validated schema for Tier 2 LLM structured receipt JSON outputs."""

    model_config = ConfigDict(extra="ignore")

    merchant_name: str | None = None
    merchant_gstin: str | None = None
    invoice_number: str | None = None
    purchase_date: str | None = None
    currency: str | None = None
    subtotal: str | None = None
    tax_total: str | None = None
    cgst_amount: str | None = None
    sgst_amount: str | None = None
    igst_amount: str | None = None
    total_amount: str | None = None
    category: str | None = None
    payment_method: str | None = None
    serial_number: str | None = None
    warranty_months: int | None = None
    return_window_days: int | None = None

    @field_validator(
        "merchant_name", "invoice_number", "category", "payment_method", "serial_number",
        mode="before",
    )
    @classmethod
    def clean_str(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        if not s or s.lower() in ("null", "none", "n/a", "unknown"):
            return None
        return s[:160]

    @field_validator("merchant_gstin", mode="before")
    @classmethod
    def clean_gstin(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip().upper()
        return s if len(s) == 15 and s.isalnum() else None

    @field_validator("currency", mode="before")
    @classmethod
    def clean_currency(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip().upper()
        return s if len(s) == 3 and s.isalpha() else None

    @field_validator("purchase_date", mode="before")
    @classmethod
    def clean_date(cls, v: Any) -> str | None:
        if v is None or v == "":
            return None
        s = str(v).strip()[:10]
        try:
            d = date.fromisoformat(s)
        except ValueError:
            return None
        if 2000 <= d.year <= date.today().year + 1:
            return d.isoformat()
        return None

    @field_validator("subtotal", "tax_total", "cgst_amount", "sgst_amount", "igst_amount", "total_amount", mode="before")
    @classmethod
    def clean_amount(cls, v: Any) -> str | None:
        return _clean_decimal_str(v)

    @field_validator("warranty_months", mode="before")
    @classmethod
    def clean_warranty(cls, v: Any) -> int | None:
        if v is None or v == "":
            return None
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            return None
        return n if 1 <= n <= 120 else None

    @field_validator("return_window_days", mode="before")
    @classmethod
    def clean_return_days(cls, v: Any) -> int | None:
        if v is None or v == "":
            return None
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            return None
        return n if 1 <= n <= 180 else None


def parse_and_validate_json(content: str) -> dict[str, Any]:
    """Extract JSON object (tolerating markdown fences from local models) and validate strictly."""
    text = content.strip()
    m = _CODE_FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    elif not text.startswith("{"):
        obj_m = _JSON_OBJ_RE.search(text)
        if obj_m:
            text = obj_m.group(0)
    raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("LLM returned non-object JSON payload")
    validated = StructuredReceiptPayload.model_validate(raw)
    return validated.model_dump(exclude_none=True)


@dataclass
class ProviderHealth:
    provider: str
    configured: bool
    reachable: bool
    model: str | None = None
    model_available: bool | None = None
    available_models: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class ProviderResult:
    data: dict[str, Any] | None
    provider: str
    model: str | None = None
    tokens_used: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    error: str | None = None


def _normalize_ollama_model(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


class LLMProvider(ABC):
    name: str

    @abstractmethod
    async def extract(
        self,
        compact_text: str,
        input_tokens_est: int,
        *,
        missing_fields: list[str] | None = None,
    ) -> ProviderResult:
        """Send minimized PII-redacted text and return validated structured JSON dict."""

    @abstractmethod
    async def health_check(self) -> ProviderHealth:
        """Probe provider reachability and configured model availability."""


class OllamaProvider(LLMProvider):
    """Local Ollama inference provider (zero API fees, full data privacy)."""

    name = "ollama"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model.strip() or "qwen2.5:3b"
        self.fallback_model = settings.ollama_fallback_model.strip()
        self.keep_alive = settings.ollama_keep_alive
        self.num_ctx = settings.ollama_num_ctx
        self.timeout = settings.ollama_timeout_seconds
        self.max_retries = settings.llm_max_retries
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout or self.timeout, transport=self._transport)

    async def health_check(self) -> ProviderHealth:
        try:
            async with self._client(timeout=min(5.0, self.timeout)) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                body = resp.json()
            models = [m.get("name", "") for m in body.get("models", []) if isinstance(m, dict) and m.get("name")]
            normalized = {_normalize_ollama_model(m) for m in models}
            primary_ok = _normalize_ollama_model(self.model) in normalized or self.model in models
            fallback_ok = bool(
                self.fallback_model
                and (_normalize_ollama_model(self.fallback_model) in normalized or self.fallback_model in models)
            )
            detail = (
                f"Model '{self.model}' ready."
                if primary_ok
                else (
                    f"Primary model '{self.model}' missing; fallback '{self.fallback_model}' ready."
                    if fallback_ok
                    else f"Server reachable, but model '{self.model}' is not pulled."
                )
            )
            return ProviderHealth(
                provider=self.name,
                configured=True,
                reachable=True,
                model=self.model,
                model_available=primary_ok or fallback_ok,
                available_models=models[:25],
                detail=detail,
            )
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                configured=True,
                reachable=False,
                model=self.model,
                model_available=False,
                detail=f"Ollama unreachable at {self.base_url}: {type(exc).__name__}",
            )

    async def _call_model(
        self,
        model_name: str,
        compact_text: str,
        input_tokens_est: int,
        *,
        missing_fields: list[str] | None = None,
    ) -> ProviderResult:
        t0 = time.perf_counter()
        prompt = build_extraction_prompt(missing_fields)
        async with self._client() as client:
            resp = await client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": model_name,
                    "stream": False,
                    "format": "json",
                    "keep_alive": self.keep_alive,
                    "options": {
                        "temperature": 0,
                        "num_ctx": self.num_ctx,
                    },
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": compact_text},
                    ],
                },
            )
            resp.raise_for_status()
            body = resp.json()
        content = body.get("message", {}).get("content", "")
        parsed = parse_and_validate_json(content)
        in_tok = int(body.get("prompt_eval_count") or input_tokens_est)
        out_tok = int(body.get("eval_count") or max(1, (len(content) + 3) // 4))
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return ProviderResult(
            data=parsed,
            provider=self.name,
            model=model_name,
            tokens_used=in_tok + out_tok,
            latency_ms=elapsed_ms,
            cost_usd=0.0,  # Local inference has zero marginal API cost
        )

    async def extract(
        self,
        compact_text: str,
        input_tokens_est: int,
        *,
        missing_fields: list[str] | None = None,
    ) -> ProviderResult:
        models_to_try = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            models_to_try.append(self.fallback_model)

        last_err = ""
        for model_name in models_to_try:
            for attempt in range(self.max_retries + 1):
                try:
                    return await self._call_model(
                        model_name, compact_text, input_tokens_est, missing_fields=missing_fields
                    )
                except httpx.HTTPStatusError as exc:
                    last_err = f"HTTP {exc.response.status_code} ({model_name})"
                    # Model missing -> skip retries and try fallback immediately
                    if exc.response.status_code == 404:
                        break
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.4 * (2 ** attempt))
                        continue
                except Exception as exc:
                    last_err = f"{type(exc).__name__} ({model_name})"
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.4 * (2 ** attempt))
                        continue
        return ProviderResult(data=None, provider=self.name, model=self.model, error=f"Ollama failed: {last_err}")


class OpenAICompatibleProvider(LLMProvider):
    """Cloud/self-hosted OpenAI-compatible chat completions provider."""

    name = "openai_compatible"
    _cost_in = 0.15
    _cost_out = 0.60

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = (settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model or "gpt-4o-mini"
        self.timeout = settings.llm_timeout_seconds
        self.max_retries = settings.llm_max_retries
        self._transport = transport

    async def health_check(self) -> ProviderHealth:
        if not self.api_key:
            return ProviderHealth(provider=self.name, configured=False, reachable=False, model=self.model, detail="LLM_API_KEY not configured.")
        return ProviderHealth(provider=self.name, configured=True, reachable=True, model=self.model, model_available=True, detail="Configured (no live billable ping performed).")

    async def extract(
        self,
        compact_text: str,
        input_tokens_est: int,
        *,
        missing_fields: list[str] | None = None,
    ) -> ProviderResult:
        if not self.api_key:
            return ProviderResult(data=None, provider=self.name, model=self.model, error="Missing LLM_API_KEY")
        prompt = build_extraction_prompt(missing_fields)
        last_err = ""
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json={
                            "model": self.model,
                            "temperature": 0,
                            "response_format": {"type": "json_object"},
                            "messages": [
                                {"role": "system", "content": prompt},
                                {"role": "user", "content": compact_text},
                            ],
                        },
                    )
                    resp.raise_for_status()
                    body = resp.json()
                content = body["choices"][0]["message"]["content"]
                parsed = parse_and_validate_json(content)
                usage = body.get("usage", {})
                in_tok = int(usage.get("prompt_tokens", input_tokens_est))
                out_tok = int(usage.get("completion_tokens", max(1, (len(content) + 3) // 4)))
                cost = (in_tok * self._cost_in + out_tok * self._cost_out) / 1_000_000.0
                return ProviderResult(
                    data=parsed,
                    provider=self.name,
                    model=self.model,
                    tokens_used=in_tok + out_tok,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cost_usd=round(cost, 6),
                )
            except Exception as exc:
                last_err = type(exc).__name__
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))
                    continue
        return ProviderResult(data=None, provider=self.name, model=self.model, error=f"OpenAI-compatible failed: {last_err}")


class GeminiProvider(LLMProvider):
    """Google Gemini generateContent structured JSON provider."""

    name = "gemini"
    _cost_in = 0.10
    _cost_out = 0.40

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = (settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model or "gemini-2.0-flash"
        self.timeout = settings.llm_timeout_seconds
        self.max_retries = settings.llm_max_retries
        self._transport = transport

    async def health_check(self) -> ProviderHealth:
        if not self.api_key:
            return ProviderHealth(provider=self.name, configured=False, reachable=False, model=self.model, detail="LLM_API_KEY not configured.")
        return ProviderHealth(provider=self.name, configured=True, reachable=True, model=self.model, model_available=True, detail="Configured (no live billable ping performed).")

    async def extract(
        self,
        compact_text: str,
        input_tokens_est: int,
        *,
        missing_fields: list[str] | None = None,
    ) -> ProviderResult:
        if not self.api_key:
            return ProviderResult(data=None, provider=self.name, model=self.model, error="Missing LLM_API_KEY")
        prompt = build_extraction_prompt(missing_fields)
        last_err = ""
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
                    resp = await client.post(
                        f"{self.base_url}/models/{self.model}:generateContent",
                        params={"key": self.api_key},
                        json={
                            "systemInstruction": {"parts": [{"text": prompt}]},
                            "contents": [{"parts": [{"text": compact_text}]}],
                            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                        },
                    )
                    resp.raise_for_status()
                    body = resp.json()
                content = body["candidates"][0]["content"]["parts"][0]["text"]
                parsed = parse_and_validate_json(content)
                meta = body.get("usageMetadata", {})
                in_tok = int(meta.get("promptTokenCount", input_tokens_est))
                out_tok = int(meta.get("candidatesTokenCount", max(1, (len(content) + 3) // 4)))
                cost = (in_tok * self._cost_in + out_tok * self._cost_out) / 1_000_000.0
                return ProviderResult(
                    data=parsed,
                    provider=self.name,
                    model=self.model,
                    tokens_used=in_tok + out_tok,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cost_usd=round(cost, 6),
                )
            except Exception as exc:
                last_err = type(exc).__name__
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))
                    continue
        return ProviderResult(data=None, provider=self.name, model=self.model, error=f"Gemini failed: {last_err}")


def get_llm_provider(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> LLMProvider | None:
    cfg = settings or get_settings()
    if cfg.llm_provider == "ollama":
        return OllamaProvider(cfg, transport=transport)
    if cfg.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(cfg, transport=transport)
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg, transport=transport)
    return None
