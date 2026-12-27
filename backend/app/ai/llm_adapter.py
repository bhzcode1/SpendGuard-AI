"""Tier 2 LLM escalation facade with prompt minimization, PII redaction, per-provider circuit breaker & health probe."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass
from typing import Any

from app.ai.providers import SYSTEM_PROMPT, ProviderHealth, get_llm_provider
from app.config import get_settings
from app.security import redact_pii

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
        if clean in seen:
            continue
        seen.add(clean)
        kept.append(clean)
    compact = "\n".join(kept)
    if len(compact) > max_chars:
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
    provider: str = "none"
    model: str | None = None
    latency_ms: int = 0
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

    def reset(self) -> None:
        self.failures = 0
        self.open_until = 0.0


_breakers: dict[str, _CircuitBreaker] = {}


def get_breaker(provider_name: str) -> _CircuitBreaker:
    if provider_name not in _breakers:
        _breakers[provider_name] = _CircuitBreaker()
    return _breakers[provider_name]


async def escalate_to_llm(raw_text: str) -> LLMResponse:
    """Escalate low-confidence OCR text to the configured Tier 2 provider (Ollama / OpenAI / Gemini).

    Never raises; gracefully returns `LLMResponse(data=None, error=...)` so pipeline falls back to Tier 0.
    """
    provider = get_llm_provider()
    if provider is None:
        return LLMResponse(data=None)

    breaker = get_breaker(provider.name)
    if not breaker.allow():
        return LLMResponse(
            data=None,
            provider=provider.name,
            error=f"{provider.name} circuit breaker open; fell back to Tier 0.",
        )

    compact_text = minimize_prompt_text(raw_text)
    input_tokens_est = estimate_tokens(SYSTEM_PROMPT + compact_text)
    result = await provider.extract(compact_text, input_tokens_est)

    if result.data is not None:
        breaker.record_success()
    else:
        breaker.record_failure()

    return LLMResponse(
        data=result.data,
        tokens_used=result.tokens_used,
        cost_usd=result.cost_usd,
        provider=result.provider,
        model=result.model,
        latency_ms=result.latency_ms,
        error=result.error,
    )


async def check_ai_provider_health() -> dict[str, Any]:
    """Return live health status for Tier 0 deterministic engine + configured Tier 2 provider."""
    settings = get_settings()
    provider = get_llm_provider(settings)
    if provider is None:
        health = ProviderHealth(
            provider="none",
            configured=False,
            reachable=False,
            detail="Tier 2 LLM disabled; running 100% local deterministic Tier 0 extraction.",
        )
    else:
        health = await provider.health_check()
    return {
        "tier0_deterministic": {"status": "ready", "ocr_enabled": settings.ocr_enabled},
        "tier2_escalation_threshold": settings.ai_escalation_confidence_threshold,
        "tier2_provider": asdict(health),
    }
