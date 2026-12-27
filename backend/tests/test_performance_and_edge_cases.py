"""Performance latency tests, malformed document edge cases, duplicate races, and deep tenant isolation."""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import create_app


@pytest_asyncio.fixture
async def client():
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


async def _register(client: AsyncClient, prefix: str) -> dict:
    r = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{prefix}-{uuid.uuid4().hex[:8]}@example.com",
            "password": "PerfPassword!2026",
            "full_name": f"Perf {prefix}",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _pct95(samples: list[float]) -> float:
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, int(round((len(ordered) - 1) * 0.95)))
    return ordered[idx]


@pytest.mark.asyncio
async def test_malformed_pdf_and_corrupt_image_do_not_crash_api(client: AsyncClient):
    u = await _register(client, "malformed")
    hdr = {"Authorization": f"Bearer {u['access_token']}"}

    # Truncated PDF header with garbage body
    r_pdf = await client.post(
        "/api/v1/receipts",
        headers=hdr,
        files={"file": ("broken.pdf", b"%PDF-1.7\n%%truncated-corrupt-stream", "application/pdf")},
        data={"async_mode": "false"},
    )
    assert r_pdf.status_code == 201
    assert r_pdf.json()["status"] in ("ready", "failed")
    assert r_pdf.json()["needs_review"] is True

    # Truncated PNG magic bytes
    r_png = await client.post(
        "/api/v1/receipts",
        headers=hdr,
        files={"file": ("broken.png", b"\x89PNG\r\n\x1a\ncorrupt-payload", "image/png")},
        data={"async_mode": "false"},
    )
    assert r_png.status_code == 201
    assert r_png.json()["status"] in ("ready", "failed")
    assert r_png.json()["needs_review"] is True


@pytest.mark.asyncio
async def test_concurrent_duplicate_uploads_and_idempotency(client: AsyncClient):
    u = await _register(client, "dup")
    hdr = {"Authorization": f"Bearer {u['access_token']}"}
    body = (
        b"TAX INVOICE\nMerchant: Horizon Electronics\n"
        b"Invoice No: HE-2026-991\nDate: 2026-10-12\nTotal: 4500.00\n"
    )

    # Same idempotency key returns same receipt ID
    r1, r2 = await asyncio.gather(
        client.post(
            "/api/v1/receipts",
            headers=hdr,
            files={"file": ("h1.txt", body, "text/plain")},
            data={"async_mode": "false", "idempotency_key": "idem-race-1"},
        ),
        client.post(
            "/api/v1/receipts",
            headers=hdr,
            files={"file": ("h1.txt", body, "text/plain")},
            data={"async_mode": "false", "idempotency_key": "idem-race-1"},
        ),
    )
    assert r1.status_code in (200, 201)
    assert r2.status_code in (200, 201)
    assert r1.json()["id"] == r2.json()["id"]

    # Distinct upload with identical content flags duplicate without deleting original
    r3 = await client.post(
        "/api/v1/receipts",
        headers=hdr,
        files={"file": ("h2.txt", body, "text/plain")},
        data={"async_mode": "false"},
    )
    assert r3.status_code == 201
    assert r3.json()["id"] != r1.json()["id"]
    assert r3.json()["is_duplicate"] is True


@pytest.mark.asyncio
async def test_deep_cross_tenant_isolation_products_events_and_notifications(client: AsyncClient):
    u1 = await _register(client, "tenant1")
    u2 = await _register(client, "tenant2")
    h1 = {"Authorization": f"Bearer {u1['access_token']}"}
    h2 = {"Authorization": f"Bearer {u2['access_token']}"}

    prod = await client.post(
        "/api/v1/products",
        headers=h1,
        json={"name": "ThinkPad X1", "brand": "Lenovo", "purchase_price": "145000.00"},
    )
    assert prod.status_code == 201, prod.text
    pid = prod.json()["id"]

    # User 2 cannot read, update, delete, or add events to User 1's product
    assert (await client.get(f"/api/v1/products/{pid}", headers=h2)).status_code == 404
    assert (await client.patch(f"/api/v1/products/{pid}", headers=h2, json={"name": "Stolen"})).status_code == 404
    assert (
        await client.post(
            f"/api/v1/products/{pid}/events",
            headers=h2,
            json={"event_type": "repair", "event_date": "2026-11-01", "title": "Hijack", "cost": "100.00"},
        )
    ).status_code == 404
    assert (await client.delete(f"/api/v1/products/{pid}", headers=h2)).status_code == 404

    # User 2 cannot see User 1's ownership cost record
    tco = await client.get("/api/v1/intelligence/ownership-cost", headers=h2)
    assert tco.status_code == 200
    assert all(p["product_id"] != pid for p in tco.json()["products"])


@pytest.mark.asyncio
async def test_api_latency_benchmarks(client: AsyncClient):
    u = await _register(client, "lat")
    hdr = {"Authorization": f"Bearer {u['access_token']}"}

    # Seed 5 receipts & 1 product
    for i in range(5):
        await client.post(
            "/api/v1/receipts",
            headers=hdr,
            files={
                "file": (
                    f"inv_{i}.txt",
                    f"Merchant: Vendor {i}\nInvoice No: INV-LAT-{i}\nDate: 2026-09-0{i + 1}\nTotal: {1000 * (i + 1)}.00\n".encode(),
                    "text/plain",
                )
            },
            data={"async_mode": "false"},
        )
    await client.post(
        "/api/v1/products",
        headers=hdr,
        json={"name": "Test Laptop", "brand": "Acer", "purchase_price": "65000.00"},
    )

    timings: dict[str, list[float]] = {
        "health_ready": [],
        "list_receipts_fts": [],
        "intelligence_ask": [],
        "ownership_cost": [],
    }

    for _ in range(10):
        t0 = time.perf_counter()
        assert (await client.get("/health/ready")).status_code == 200
        timings["health_ready"].append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        assert (await client.get("/api/v1/receipts", headers=hdr, params={"q": "Vendor"})).status_code == 200
        timings["list_receipts_fts"].append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        assert (
            await client.post(
                "/api/v1/intelligence/ask",
                headers=hdr,
                json={"question": "How much did I spend this year?"},
            )
        ).status_code == 200
        timings["intelligence_ask"].append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        assert (await client.get("/api/v1/intelligence/ownership-cost", headers=hdr)).status_code == 200
        timings["ownership_cost"].append((time.perf_counter() - t0) * 1000.0)

    print("\nAPI Latency Benchmarks (10 iterations, live PostgreSQL 16):")
    for name, vals in timings.items():
        p50 = statistics.median(vals)
        p95 = _pct95(vals)
        print(f"  {name}: p50={p50:.1f}ms p95={p95:.1f}ms max={max(vals):.1f}ms")
        assert p95 < 500.0, f"{name} p95 too slow: {p95:.1f}ms"
