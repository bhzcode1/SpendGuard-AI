"""Tests for modular AI providers (Ollama, OpenAI-compatible, Gemini), schema validation, fallback, and health checks."""

from __future__ import annotations

import json

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.ai.llm_adapter import check_ai_provider_health, escalate_to_llm, get_breaker
from app.ai.providers import (
    GeminiProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    parse_and_validate_json,
)
from app.config import Settings, get_settings
from app.main import create_app


def test_strict_json_validation_and_code_fence_stripping():
    fenced = """```json
    {
      "merchant_name": "Croma",
      "merchant_gstin": "27AAACI1681G1ZP",
      "invoice_number": "CRM-99",
      "purchase_date": "2026-11-15",
      "currency": "inr",
      "total_amount": "₹24,990.00",
      "subtotal": "-100.00",
      "warranty_months": 12,
      "return_window_days": 999,
      "extra_hallucinated_key": "ignored"
    }
    ```"""
    parsed = parse_and_validate_json(fenced)
    assert parsed["merchant_name"] == "Croma"
    assert parsed["currency"] == "INR"
    assert parsed["total_amount"] == "24990.00"
    assert parsed["warranty_months"] == 12
    # Negative amount, out-of-range return days, and unknown keys MUST be dropped
    assert "subtotal" not in parsed
    assert "return_window_days" not in parsed
    assert "extra_hallucinated_key" not in parsed


def test_parse_rejects_non_object_json():
    with pytest.raises(ValueError):
        parse_and_validate_json('["not", "an", "object"]')


@pytest.mark.asyncio
async def test_ollama_provider_extract_and_health_check():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content)
            assert body["model"] == "qwen2.5:3b"
            assert body["format"] == "json"
            assert body["stream"] is False
            return httpx.Response(
                200,
                json={
                    "message": {
                        "content": json.dumps(
                            {
                                "merchant_name": "Reliance Digital",
                                "total_amount": "29500.00",
                                "purchase_date": "2026-10-20",
                            }
                        )
                    },
                    "prompt_eval_count": 140,
                    "eval_count": 48,
                },
            )
        return httpx.Response(404)

    settings = Settings(llm_provider="ollama", ollama_model="qwen2.5:3b", llm_max_retries=0)
    provider = OllamaProvider(settings, transport=httpx.MockTransport(handler))

    health = await provider.health_check()
    assert health.reachable is True
    assert health.model_available is True
    assert "qwen2.5:3b" in health.available_models

    res = await provider.extract("Reliance Digital Total 29500.00", 20)
    assert res.data is not None
    assert res.data["merchant_name"] == "Reliance Digital"
    assert res.tokens_used == 188
    assert res.cost_usd == 0.0
    assert res.error is None


@pytest.mark.asyncio
async def test_ollama_fallback_model_when_primary_missing():
    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            body = json.loads(request.content)
            seen_models.append(body["model"])
            if body["model"] == "qwen2.5:7b-instruct":
                return httpx.Response(404, json={"error": "model not found"})
            return httpx.Response(
                200,
                json={
                    "message": {"content": '{"merchant_name": "Amazon", "total_amount": "999.00"}'},
                    "prompt_eval_count": 80,
                    "eval_count": 20,
                },
            )
        return httpx.Response(200, json={"models": [{"name": "llama3.2:3b"}]})

    settings = Settings(
        llm_provider="ollama",
        ollama_model="qwen2.5:7b-instruct",
        ollama_fallback_model="llama3.2:3b",
        llm_max_retries=0,
    )
    provider = OllamaProvider(settings, transport=httpx.MockTransport(handler))
    health = await provider.health_check()
    assert health.reachable is True and health.model_available is True
    assert "fallback" in health.detail.lower()

    res = await provider.extract("Amazon 999.00", 15)
    assert seen_models == ["qwen2.5:7b-instruct", "llama3.2:3b"]
    assert res.model == "llama3.2:3b"
    assert res.data is not None and res.data["merchant_name"] == "Amazon"


@pytest.mark.asyncio
async def test_ollama_timeout_and_graceful_failure():
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    settings = Settings(llm_provider="ollama", ollama_model="qwen2.5:3b", llm_max_retries=0)
    provider = OllamaProvider(settings, transport=httpx.MockTransport(handler))
    health = await provider.health_check()
    assert health.reachable is False and health.model_available is False

    res = await provider.extract("Receipt text", 10)
    assert res.data is None
    assert res.error is not None and "ConnectError" in res.error


@pytest.mark.asyncio
async def test_openai_and_gemini_providers_preserved():
    def openai_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"merchant_name": "Apple", "total_amount": "14500.00"}'}}],
                "usage": {"prompt_tokens": 90, "completion_tokens": 25},
            },
        )

    def gemini_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"merchant_name": "Dell", "total_amount": "85000.00"}'}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 30},
            },
        )

    s_oai = Settings(llm_provider="openai_compatible", llm_api_key="test-key", llm_max_retries=0)
    r_oai = await OpenAICompatibleProvider(s_oai, transport=httpx.MockTransport(openai_handler)).extract("Apple", 10)
    assert r_oai.data and r_oai.data["merchant_name"] == "Apple" and r_oai.cost_usd > 0

    s_gem = Settings(llm_provider="gemini", llm_api_key="test-key", llm_max_retries=0)
    r_gem = await GeminiProvider(s_gem, transport=httpx.MockTransport(gemini_handler)).extract("Dell", 10)
    assert r_gem.data and r_gem.data["merchant_name"] == "Dell" and r_gem.cost_usd > 0


@pytest.mark.asyncio
async def test_circuit_breaker_and_ai_status_endpoint(monkeypatch):
    get_breaker("ollama").reset()
    status_info = await check_ai_provider_health()
    assert status_info["tier0_deterministic"]["status"] == "ready"

    # Disabled provider never calls network
    monkeypatch.setenv("LLM_PROVIDER", "none")
    get_settings.cache_clear()
    resp = await escalate_to_llm("Some text")
    assert resp.data is None

    # Verify authenticated /intelligence/ai-status endpoint
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        assert (await ac.get("/api/v1/intelligence/ai-status")).status_code == 401
        reg = await ac.post(
            "/api/v1/auth/register",
            json={"email": "aistatus-test@example.com", "password": "StrongPassword!123", "full_name": "AI Check"},
        )
        if reg.status_code == 409:
            reg = await ac.post(
                "/api/v1/auth/login",
                json={"email": "aistatus-test@example.com", "password": "StrongPassword!123"},
            )
        hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        st = await ac.get("/api/v1/intelligence/ai-status", headers=hdr)
        assert st.status_code == 200
        assert "tier0_deterministic" in st.json() and "tier2_provider" in st.json()
        await ac.delete("/api/v1/account/me", headers=hdr)


@pytest.mark.asyncio
async def test_targeted_prompt_token_savings_and_singleflight(monkeypatch):
    import asyncio

    from app.ai.extractor import extract_tier0
    from app.ai.llm_adapter import estimate_tokens
    from app.ai.pipeline import compute_missing_fields, enrich_provenance_metadata
    from app.ai.providers import SYSTEM_PROMPT, ProviderResult, build_extraction_prompt

    full_tok = estimate_tokens(SYSTEM_PROMPT)
    targeted_prompt = build_extraction_prompt(["invoice_number", "total_amount"])
    targeted_tok = estimate_tokens(targeted_prompt)
    assert targeted_tok < full_tok * 0.45  # >55% prompt-token reduction when asking only for missing fields

    # Singleflight coalesces 2 concurrent identical LLM requests into 1 underlying provider call
    call_count = 0

    class FakeProvider:
        name = "fake_local"

        async def extract(self, compact_text: str, input_tokens_est: int, *, missing_fields=None):
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.05)
            return ProviderResult(
                data={"merchant_name": "Croma", "total_amount": "500.00"},
                provider="fake_local",
                model="fake-3b",
                tokens_used=120,
                latency_ms=50,
                cost_usd=0.0,
            )

    monkeypatch.setattr("app.ai.llm_adapter.get_llm_provider", lambda: FakeProvider())
    r1, r2 = await asyncio.gather(
        escalate_to_llm("Croma Total 500.00", missing_fields=["merchant_name"]),
        escalate_to_llm("Croma Total 500.00", missing_fields=["merchant_name"]),
    )
    assert call_count == 1
    assert r1.data == r2.data
    assert r1.coalesced != r2.coalesced
    assert r1.tokens_used + r2.tokens_used == 120

    # Verify rich provenance metadata (source_document + verification_status)
    ext = extract_tier0("Croma\nInvoice No: CRM-1\nDate: 2026-11-01\nGrand Total: 500.00")
    missing = compute_missing_fields(ext)
    assert "total_amount" not in missing
    assert "warranty_months" in missing
    enrich_provenance_metadata(ext, "croma.pdf (abc123def456)")
    assert ext.provenance["total_amount"]["source_document"] == "croma.pdf (abc123def456)"
    assert ext.provenance["total_amount"]["verification_status"] == "extracted"
