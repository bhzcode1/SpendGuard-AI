"""Negative security & isolation tests covering JWT tampering, uploads, SQLi, revocation, and CSP."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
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
            "password": "StrongPassword!2026",
            "full_name": f"Sec {prefix}",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_forged_and_expired_jwts_rejected(client: AsyncClient):
    # alg: none forged token
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(
        json.dumps({"sub": str(uuid.uuid4()), "type": "access", "iat": 1, "exp": 9999999999}).encode()
    ).rstrip(b"=").decode()
    none_token = f"{header}.{payload}."
    assert (await client.get("/api/v1/account/me", headers={"Authorization": f"Bearer {none_token}"})).status_code == 401

    # Wrong signing secret
    wrong = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "iat": datetime.now(UTC), "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "completely-wrong-secret-key-0123456789abcdef",
        algorithm="HS256",
    )
    assert (await client.get("/api/v1/account/me", headers={"Authorization": f"Bearer {wrong}"})).status_code == 401

    # Expired token signed with real secret
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "access",
            "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (await client.get("/api/v1/account/me", headers={"Authorization": f"Bearer {expired}"})).status_code == 401

    # Wrong token type claim
    wrong_type = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "refresh",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (await client.get("/api/v1/account/me", headers={"Authorization": f"Bearer {wrong_type}"})).status_code == 401


@pytest.mark.asyncio
async def test_upload_validation_and_oversized_rejection(client: AsyncClient, monkeypatch):
    user = await _register(client, "upload")
    hdr = {"Authorization": f"Bearer {user['access_token']}"}

    # Binary ELF/null-byte masquerading as PDF
    r_bad = await client.post(
        "/api/v1/receipts",
        headers=hdr,
        files={"file": ("evil.pdf", b"\x7fELF\x00\x00\x00\x00malicious", "application/pdf")},
        data={"async_mode": "false"},
    )
    assert r_bad.status_code == 400

    # Oversized upload rejected with 413
    monkeypatch.setenv("STORAGE_MAX_UPLOAD_BYTES", "1024")
    get_settings.cache_clear()
    try:
        r_big = await client.post(
            "/api/v1/receipts",
            headers=hdr,
            files={"file": ("huge.txt", b"A" * 4096, "text/plain")},
            data={"async_mode": "false"},
        )
        assert r_big.status_code == 413
    finally:
        monkeypatch.delenv("STORAGE_MAX_UPLOAD_BYTES", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_sqli_search_safe_and_download_csp_and_isolation(client: AsyncClient):
    u1 = await _register(client, "iso1")
    u2 = await _register(client, "iso2")
    h1 = {"Authorization": f"Bearer {u1['access_token']}"}
    h2 = {"Authorization": f"Bearer {u2['access_token']}"}

    up = await client.post(
        "/api/v1/receipts",
        headers=h1,
        files={"file": ("../../etc/passwd.txt", b"Tax Invoice\nMerchant: Acme Corp\nTotal: 500.00\n", "text/plain")},
        data={"async_mode": "false"},
    )
    assert up.status_code == 201, up.text
    rid = up.json()["id"]

    # Path traversal sanitized in filename & download includes sandbox CSP + nosniff
    dl = await client.get(f"/api/v1/receipts/{rid}/file?inline=true", headers=h1)
    assert dl.status_code == 200
    assert dl.headers["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in dl.headers["Content-Security-Policy"]
    assert ".." not in dl.headers["Content-Disposition"]

    # User 2 cannot access User 1's receipt or file
    assert (await client.get(f"/api/v1/receipts/{rid}", headers=h2)).status_code == 404
    assert (await client.get(f"/api/v1/receipts/{rid}/file", headers=h2)).status_code == 404

    # SQL-injection-like search returns safely (no 500, no unauthorized leakage)
    sqli = await client.get("/api/v1/receipts", headers=h2, params={"q": "' OR '1'='1' --"})
    assert sqli.status_code == 200
    assert sqli.json()["total"] == 0


@pytest.mark.asyncio
async def test_password_change_revokes_existing_refresh_tokens(client: AsyncClient):
    u = await _register(client, "pwrev")
    hdr = {"Authorization": f"Bearer {u['access_token']}"}
    old_refresh = u["refresh_token"]

    cp = await client.post(
        "/api/v1/account/change-password",
        headers=hdr,
        json={"current_password": "StrongPassword!2026", "new_password": "EvenStronger!2027"},
    )
    assert cp.status_code == 204

    # Old refresh token must be rejected after password rotation
    rf = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert rf.status_code == 401

    # New password works
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": u["user"]["email"], "password": "EvenStronger!2027"},
    )
    assert login.status_code == 200
