"""End-to-end integration tests running against live PostgreSQL 16."""

from __future__ import annotations

import io
import os
import tempfile
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# Ensure storage uses a clean temp dir for tests and disable background worker loop
_TMP_STORAGE = tempfile.mkdtemp(prefix="spendguard_test_storage_")
os.environ["ENVIRONMENT"] = "testing"
os.environ["STORAGE_LOCAL_PATH"] = _TMP_STORAGE

from app.ai.gst import compute_gstin_check_char  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402

get_settings.cache_clear()


def _pdf_invoice(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    c.setFont("Helvetica", 11)
    for line in lines:
        c.drawString(50, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


@pytest_asyncio.fixture
async def client():
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


async def _register(ac: AsyncClient, prefix: str) -> dict:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    resp = await ac.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword!123", "full_name": f"Test {prefix}"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_health_and_security_headers(client: AsyncClient):
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "X-Request-ID" in r.headers


@pytest.mark.asyncio
async def test_auth_rotation_and_reuse_detection(client: AsyncClient):
    user = await _register(client, "rot")
    rt1 = user["refresh_token"]
    # Rotate once -> valid
    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert r2.status_code == 200
    rt2 = r2.json()["refresh_token"]
    assert rt2 != rt1

    # Replay revoked rt1 -> MUST return 401 AND revoke the entire family including rt2
    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert replay.status_code == 401

    after_revocation = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
    assert after_revocation.status_code == 401

    # Cleanup
    await client.delete("/api/v1/account/me", headers=_auth_hdr(user["access_token"]))


@pytest.mark.asyncio
async def test_full_e2e_lifecycle_intelligence_sync_and_tenant_isolation(client: AsyncClient):
    alice = await _register(client, "alice")
    bob = await _register(client, "bob")
    ha = _auth_hdr(alice["access_token"])
    hb = _auth_hdr(bob["access_token"])

    today = date.today()
    gstin = "29AADCA4865K1Z" + compute_gstin_check_char("29AADCA4865K1Z")
    laptop_pdf = _pdf_invoice([
        "Amazon Seller Services Pvt Ltd",
        "TAX INVOICE",
        f"GSTIN: {gstin}",
        "Invoice No: AMZ-LAP-1001",
        f"Invoice Date: {today.isoformat()}",
        "Dell XPS 13 Laptop 8471 1 118000.00",
        "Serial No: DLXPS998877",
        "Subtotal: 100000.00",
        "CGST 9%: 9000.00",
        "SGST 9%: 9000.00",
        "Grand Total: INR 118000.00",
        "1 Year Manufacturer Warranty",
        "10 days easy return",
    ])

    # 1. Upload digital PDF invoice
    up = await client.post(
        "/api/v1/receipts",
        headers=ha,
        files={"file": ("dell_xps.pdf", laptop_pdf, "application/pdf")},
        data={"idempotency_key": f"idem-{uuid.uuid4().hex}"},
    )
    assert up.status_code == 201, up.text
    rec = up.json()
    rid = rec["id"]
    assert rec["status"] == "ready"
    assert rec["merchant_name"] == "Amazon"
    assert rec["gstin_valid"] is True
    assert float(rec["total_amount"]) == 118000.0
    assert rec["serial_number"] == "DLXPS998877"
    assert rec["warranty_months"] == 12
    assert rec["is_duplicate"] is False

    # 2. Reject spoofed executable disguised as JPEG
    bad_up = await client.post(
        "/api/v1/receipts",
        headers=ha,
        files={"file": ("malware.jpg", b"MZ\x90\x00\x03\x00\x00bad", "image/jpeg")},
    )
    assert bad_up.status_code == 400

    # 3. Duplicate upload flagged (NOT discarded)
    dup_up = await client.post(
        "/api/v1/receipts",
        headers=ha,
        files={"file": ("dell_xps_copy.pdf", laptop_pdf, "application/pdf")},
    )
    assert dup_up.status_code == 201
    assert dup_up.json()["is_duplicate"] is True
    assert dup_up.json()["duplicate_of_id"] == rid

    # 4. Strict tenant isolation (Bob cannot access Alice's receipt or file)
    assert (await client.get(f"/api/v1/receipts/{rid}", headers=hb)).status_code == 404
    assert (await client.get(f"/api/v1/receipts/{rid}/file", headers=hb)).status_code == 404
    assert (await client.patch(f"/api/v1/receipts/{rid}", headers=hb, json={"notes": "hacked"})).status_code == 404
    assert (await client.delete(f"/api/v1/receipts/{rid}", headers=hb)).status_code == 404

    # 5. Original file download integrity
    dl = await client.get(f"/api/v1/receipts/{rid}/file", headers=ha)
    assert dl.status_code == 200
    assert dl.content == laptop_pdf
    assert dl.headers["X-Content-Type-Options"] == "nosniff"

    # 6. Create product from receipt + add repair event + claim packet
    prod_resp = await client.post(
        "/api/v1/products",
        headers=ha,
        json={
            "name": "Dell XPS 13 Laptop",
            "brand": "Dell",
            "model_number": "9340",
            "category": "Electronics",
            "purchase_receipt_id": rid,
            "warranty_expiry": (today + timedelta(days=20)).isoformat(),
        },
    )
    assert prod_resp.status_code == 201, prod_resp.text
    pid = prod_resp.json()["id"]
    assert prod_resp.json()["serial_number"] == "DLXPS998877"

    ev_resp = await client.post(
        f"/api/v1/products/{pid}/events",
        headers=ha,
        json={
            "event_type": "repair",
            "event_date": today.isoformat(),
            "title": "Display hinge service",
            "provider_name": "Dell Service Center",
            "cost": "14500.00",
        },
    )
    assert ev_resp.status_code == 201
    prod_detail = (await client.get(f"/api/v1/products/{pid}", headers=ha)).json()
    assert float(prod_detail["total_repair_cost"]) == 14500.0

    packet = (await client.get(f"/api/v1/products/{pid}/claim-packet", headers=ha)).json()
    assert packet["warranty_status"] == "active"
    assert len(packet["documents"]) == 1
    assert len(packet["service_and_repair_history"]) == 2

    # 7. Personal Purchase Intelligence (SQL-first, 0 LLM tokens)
    q1 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "Where did I buy my laptop?"})).json()
    assert q1["tokens_used"] == 0 and len(q1["citations"]) >= 1

    q2 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "How much did I spend on electronics this year?"})).json()
    assert q2["intent"] == "spend_aggregate" and q2["data"]["total_amount"] >= 118000.0

    dup_id = dup_up.json()["id"]
    q3 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "Which products have warranties expiring soon?"})).json()
    assert q3["intent"] == "warranty_expiring" and q3["data"]["count"] == 1
    assert all(c["id"] != dup_id for c in q3["citations"])

    q_ret = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "Upcoming return deadlines"})).json()
    assert q_ret["intent"] == "return_deadlines"
    assert all(c["id"] != dup_id for c in q_ret["citations"])

    alerts = (await client.get("/api/v1/intelligence/alerts", headers=ha, params={"warranty_days": 365, "return_days": 30})).json()
    assert any(x["id"] == rid for x in alerts["warranties_expiring"])
    assert all(x["id"] != dup_id for x in alerts["warranties_expiring"])
    assert any(x["id"] == rid for x in alerts["returns_expiring"])
    assert all(x["id"] != dup_id for x in alerts["returns_expiring"])
    assert any(x["id"] == dup_id for x in alerts["duplicates"])

    q4 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "How much have I spent repairing my laptop?"})).json()
    assert q4["intent"] == "repair_spend" and q4["data"]["total_repair_cost"] == 14500.0

    q5 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "How much GST did I pay this year?"})).json()
    assert q5["intent"] == "gst_summary" and q5["data"]["tax_total"] == 18000.0

    q6 = (await client.post("/api/v1/intelligence/ask", headers=ha, json={"question": "Show my top merchants"})).json()
    assert q6["intent"] == "top_merchants" and q6["data"]["merchants"][0]["merchant"] == "Amazon"

    tco = (await client.get("/api/v1/intelligence/ownership-cost", headers=ha)).json()
    assert tco["portfolio"]["product_count"] == 1
    assert tco["portfolio"]["total_cost_of_ownership"] == 132500.0

    # 8. Notifications auto-generate warranty/return/duplicate alerts
    notifs = (await client.get("/api/v1/notifications", headers=ha)).json()
    kinds = {n["kind"] for n in notifs}
    assert "duplicate" in kinds
    assert "warranty_expiring" in kinds

    # 9. Offline Sync: push valid edit, then push stale base_version -> conflict recorded & resolved
    pull = (await client.get("/api/v1/sync/pull", headers=ha)).json()
    srv_rec = next(x for x in pull["receipts"] if x["id"] == rid)
    v_cur = srv_rec["sync_version"]

    push_ok = (await client.post(
        "/api/v1/sync/push",
        headers=ha,
        json={
            "mutations": [{
                "client_mutation_id": "m1",
                "entity_type": "receipt",
                "entity_id": rid,
                "operation": "upsert",
                "base_version": v_cur,
                "payload": {"notes": "Office work laptop"},
            }]
        },
    )).json()
    assert "m1" in push_ok["applied"]

    push_conflict = (await client.post(
        "/api/v1/sync/push",
        headers=ha,
        json={
            "mutations": [{
                "client_mutation_id": "m2",
                "entity_type": "receipt",
                "entity_id": rid,
                "operation": "upsert",
                "base_version": v_cur,  # intentionally stale!
                "payload": {"notes": "Offline conflicting note"},
            }]
        },
    )).json()
    assert len(push_conflict["conflicts"]) == 1
    cid = push_conflict["conflicts"][0]["id"]
    resolved = (await client.post(
        f"/api/v1/sync/conflicts/{cid}/resolve",
        headers=ha,
        json={"resolution": "merged", "merged_payload": {"notes": "Office laptop (merged)"}},
    )).json()
    assert resolved["resolution"] == "merged"
    final_rec = (await client.get(f"/api/v1/receipts/{rid}", headers=ha)).json()
    assert final_rec["notes"] == "Office laptop (merged)"

    # 10. CSV Export + IMAP SSRF guard + GDPR Export
    csv_resp = await client.get("/api/v1/receipts/export/csv", headers=ha)
    assert csv_resp.status_code == 200 and "AMZ-LAP-1001" in csv_resp.text

    ssrf = await client.post(
        "/api/v1/receipts/import/imap",
        headers=ha,
        json={"host": "169.254.169.254", "username": "u", "password": "p"},
    )
    assert ssrf.status_code == 400

    export = (await client.get("/api/v1/account/export", headers=ha)).json()
    assert len(export["receipts"]) == 2
    assert len(export["products"]) == 1

    # 11. Secure deletion erases both users cleanly
    assert (await client.delete("/api/v1/account/me", headers=ha)).status_code == 204
    assert (await client.delete("/api/v1/account/me", headers=hb)).status_code == 204


@pytest.mark.asyncio
async def test_security_cookie_csv_and_sync_validation(client: AsyncClient):
    user = await _register(client, "sec")
    hdr = _auth_hdr(user["access_token"])

    # HttpOnly refresh cookie was set on register & works with empty body
    set_cookie = client.cookies.get("sg_refresh")
    assert set_cookie is not None
    r_ref = await client.post("/api/v1/auth/refresh", json={"device_name": "web"})
    assert r_ref.status_code == 200
    hdr = _auth_hdr(r_ref.json()["access_token"])

    # CSV formula injection neutralization
    up = await client.post(
        "/api/v1/receipts",
        headers=hdr,
        files={"file": ("formula.txt", b"Test Store\nDate: 2026-12-01\nTotal: 100.00\n", "text/plain")},
    )
    assert up.status_code == 201
    rid = up.json()["id"]
    await client.patch(f"/api/v1/receipts/{rid}", headers=hdr, json={"merchant_name": "=CMD|'/C calc'!A0"})
    csv_out = (await client.get("/api/v1/receipts/export/csv", headers=hdr)).text
    assert "'=CMD" in csv_out

    # Negative amount pushed via offline sync MUST be rejected cleanly, not crash or persist
    push_bad = (
        await client.post(
            "/api/v1/sync/push",
            headers=hdr,
            json={
                "mutations": [
                    {
                        "client_mutation_id": "bad-neg",
                        "entity_type": "receipt",
                        "entity_id": rid,
                        "operation": "upsert",
                        "payload": {"total_amount": "-500.00"},
                    }
                ]
            },
        )
    ).json()
    assert any(x["client_mutation_id"] == "bad-neg" for x in push_bad["rejected"])

    # Logout clears cookie & revokes token
    out = await client.post("/api/v1/auth/logout", headers=hdr, json={})
    assert out.status_code == 204

    # Cleanup
    fresh = await client.post("/api/v1/auth/login", json={"email": user["user"]["email"], "password": "StrongPassword!123"})
    await client.delete("/api/v1/account/me", headers=_auth_hdr(fresh.json()["access_token"]))
