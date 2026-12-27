"""Tests for structured log redaction, W3C traceparent, Prometheus metrics, and readiness checks."""

from __future__ import annotations

import os
import tempfile

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

_TMP_STORAGE = tempfile.mkdtemp(prefix="spendguard_obs_storage_")
os.environ["ENVIRONMENT"] = "testing"
os.environ["STORAGE_LOCAL_PATH"] = _TMP_STORAGE

from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.observability import (  # noqa: E402
    MetricsRegistry,
    metrics,
    normalize_route_group,
    parse_or_create_traceparent,
    redact_sensitive_processor,
)

get_settings.cache_clear()


@pytest_asyncio.fixture
async def client():
    metrics.reset()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


def test_log_redaction_processor():
    event = {
        "event": "auth_attempt",
        "email": "u@example.com",
        "password": "super-secret-password",
        "access_token": "jwt.abc.def",
        "nested": {
            "authorization": "Bearer xyz",
            "api_key": "sk-123",
            "raw_text": "confidential receipt text",
            "ok": "visible",
        },
        "items": [{"refresh_token": "tok-999", "count": 2}],
    }
    cleaned = redact_sensitive_processor(None, "info", event)
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["access_token"] == "[REDACTED]"
    assert cleaned["nested"]["authorization"] == "[REDACTED]"
    assert cleaned["nested"]["api_key"] == "[REDACTED]"
    assert cleaned["nested"]["raw_text"] == "[REDACTED]"
    assert cleaned["nested"]["ok"] == "visible"
    assert cleaned["items"][0]["refresh_token"] == "[REDACTED]"
    assert cleaned["items"][0]["count"] == 2
    assert cleaned["email"] == "u@example.com"


def test_traceparent_parse_and_mint():
    incoming = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    trace_id, span_id, outbound = parse_or_create_traceparent(incoming)
    assert trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert len(span_id) == 16
    assert span_id != "00f067aa0ba902b7"
    assert outbound == f"00-{trace_id}-{span_id}-01"

    bad_tid, bad_sid, bad_out = parse_or_create_traceparent("invalid-header")
    assert len(bad_tid) == 32
    assert len(bad_sid) == 16
    assert bad_out == f"00-{bad_tid}-{bad_sid}-01"


def test_normalize_route_group_bounds_cardinality():
    assert (
        normalize_route_group("/api/v1/receipts/123e4567-e89b-12d3-a456-426614174000/file")
        == "/api/v1/receipts/{id}/file"
    )
    assert normalize_route_group("/api/v1/items/42/details") == "/api/v1/items/{id}/details"


def test_metrics_registry_prometheus_and_snapshot():
    reg = MetricsRegistry()
    reg.record_http_request(method="GET", path="/api/v1/receipts/123e4567-e89b-12d3-a456-426614174000", status_code=200, latency_ms=12.4)
    reg.record_http_request(method="GET", path="/api/v1/receipts/123e4567-e89b-12d3-a456-426614174001", status_code=500, latency_ms=48.0)
    reg.record_pipeline_run(method="pdf_text", latency_ms=18.5, cache_hit=True)
    reg.record_llm_call(provider="ollama", outcome="success", tokens=240, cost_usd=0.0)
    reg.record_llm_call(provider="ollama", outcome="coalesced", coalesced=True)
    reg.record_job_event("completed", 3)

    snap = reg.snapshot()
    assert snap["http_requests_total"] == 2
    assert snap["http_errors_5xx"] == 1
    assert snap["pipeline"]["cache_hits"] == 1
    assert snap["llm"]["tokens_total"]["ollama"] == 240
    assert snap["llm"]["coalesced_total"] == 1
    assert snap["jobs"]["completed"] == 3

    prom = reg.render_prometheus(queue_depth={"pending": 2, "running": 1, "dead": 0})
    assert 'spendguard_http_requests_total{method="GET",route="/api/v1/receipts/{id}",status="2xx"} 1' in prom
    assert 'spendguard_llm_tokens_total{provider="ollama"} 240' in prom
    assert 'spendguard_llm_coalesced_total 1' in prom
    assert 'spendguard_job_queue_depth{status="pending"} 2' in prom


@pytest.mark.asyncio
async def test_health_ready_traceparent_and_metrics_endpoints(client: AsyncClient):
    incoming_tp = "00-11111111111111112222222222222222-3333333333333333-01"
    r = await client.get(
        "/health/ready",
        headers={"X-Request-ID": "req-obs-1", "traceparent": incoming_tp},
    )
    assert r.status_code == 200
    assert r.headers["X-Request-ID"] == "req-obs-1"
    assert r.headers["traceparent"].startswith("00-11111111111111112222222222222222-")
    body = r.json()
    assert body["database"] == "ok"
    assert isinstance(body["db_latency_ms"], (int, float))
    assert body["storage_writable"] is True
    assert set(body["job_queue"].keys()) == {"pending", "running", "dead"}

    m = await client.get("/metrics")
    assert m.status_code == 200
    assert "text/plain" in m.headers["content-type"]
    assert "spendguard_http_requests_total" in m.text
    assert 'spendguard_job_queue_depth{status="pending"}' in m.text

    mj = await client.get("/metrics?format=json")
    assert mj.status_code == 200
    assert mj.json()["http_requests_total"] >= 1


@pytest.mark.asyncio
async def test_metrics_endpoint_requires_token_when_configured(monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "obs-secret-token")
    get_settings.cache_clear()
    try:
        app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            denied = await ac.get("/metrics")
            assert denied.status_code == 401
            wrong = await ac.get("/metrics", headers={"Authorization": "Bearer wrong"})
            assert wrong.status_code == 401
            ok = await ac.get("/metrics", headers={"Authorization": "Bearer obs-secret-token"})
            assert ok.status_code == 200
            ok_hdr = await ac.get("/metrics", headers={"X-Metrics-Token": "obs-secret-token"})
            assert ok_hdr.status_code == 200
    finally:
        monkeypatch.delenv("METRICS_TOKEN", raising=False)
        get_settings.cache_clear()
