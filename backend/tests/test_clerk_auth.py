"""Tests for Clerk RS256 JWKS verification, key rotation, verified-email linking, and hybrid auth modes."""

from __future__ import annotations

import json
import time
import uuid
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clerk_auth
from app.config import Settings
from app.database import AsyncSessionLocal
from app.models import User
from app.security import hash_password, verify_password


def _make_rsa_pair(kid: str):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, public_jwk


def _sign_clerk_jwt(private_key, kid: str, *, sub: str, iss: str = "https://clerk.example.dev", **extra):
    now = int(time.time())
    payload = {"sub": sub, "iss": iss, "iat": now - 5, "exp": now + 300, **extra}
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})


def _mock_httpx_jwks(jwks_payload: dict):
    class _Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return jwks_payload

    client = AsyncMock()
    client.get = AsyncMock(return_value=_Resp())
    cm = AsyncMock()
    cm.__aenter__.return_value = client
    cm.__aexit__.return_value = None
    return cm, client


@pytest.mark.asyncio
async def test_clerk_rs256_verify_cache_and_rotation():
    clerk_auth.clear_jwks_cache()
    priv1, jwk1 = _make_rsa_pair("kid-1")
    priv2, jwk2 = _make_rsa_pair("kid-2")
    cfg = Settings(
        auth_mode="hybrid",
        clerk_issuer="https://clerk.example.dev",
        clerk_authorized_parties="http://localhost:5173",
    )

    tok1 = _sign_clerk_jwt(priv1, "kid-1", sub="user_clerk_1", azp="http://localhost:5173")
    cm1, client1 = _mock_httpx_jwks({"keys": [jwk1]})
    with patch("app.clerk_auth.httpx.AsyncClient", return_value=cm1):
        claims = await clerk_auth.verify_clerk_token(tok1, cfg)
        assert claims["sub"] == "user_clerk_1"
        # Second verification hits cache without extra HTTP call
        await clerk_auth.verify_clerk_token(tok1, cfg)
        assert client1.get.call_count == 1

    # Key rotation: unknown kid-2 triggers a single forced JWKS refresh
    tok2 = _sign_clerk_jwt(priv2, "kid-2", sub="user_clerk_2", azp="http://localhost:5173")
    cm2, client2 = _mock_httpx_jwks({"keys": [jwk2]})
    with patch("app.clerk_auth.httpx.AsyncClient", return_value=cm2):
        claims2 = await clerk_auth.verify_clerk_token(tok2, cfg)
        assert claims2["sub"] == "user_clerk_2"
        assert client2.get.call_count == 1

    # Wrong azp rejected
    bad_azp = _sign_clerk_jwt(priv2, "kid-2", sub="user_clerk_2", azp="https://evil.example.com")
    with pytest.raises(jwt.InvalidTokenError):
        await clerk_auth.verify_clerk_token(bad_azp, cfg)

    # Wrong issuer rejected
    bad_iss = _sign_clerk_jwt(priv2, "kid-2", sub="user_clerk_2", iss="https://other.example.dev", azp="http://localhost:5173")
    with pytest.raises(jwt.InvalidTokenError):
        await clerk_auth.verify_clerk_token(bad_iss, cfg)

    clerk_auth.clear_jwks_cache()


@pytest.mark.asyncio
async def test_clerk_verified_email_linking_and_unverified_isolation():
    suffix = uuid.uuid4().hex[:8]
    existing_email = f"clerk-link-{suffix}@example.com"
    clerk_id_verified = f"user_ver_{suffix}"
    clerk_id_unver = f"user_unver_{suffix}"
    clerk_id_new = f"user_new_{suffix}"
    cfg = Settings(auth_mode="hybrid", clerk_issuer="https://clerk.example.dev")

    async with AsyncSessionLocal() as db:
        local_user = User(
            email=existing_email,
            password_hash=hash_password("LocalPass!2026"),
            full_name="Existing Local",
            is_active=True,
        )
        db.add(local_user)
        await db.commit()
        await db.refresh(local_user)
        local_user_id = local_user.id

        # Unverified email claim MUST NOT hijack the existing local user
        with pytest.raises(IntegrityError):
            await clerk_auth.get_or_provision_clerk_user(
                db,
                {"sub": clerk_id_unver, "email": existing_email, "email_verified": False},
                cfg,
            )
        check = (await db.execute(select(User).where(User.id == local_user_id))).scalar_one()
        assert check.clerk_user_id is None

        # Verified email claim safely links existing user preserving internal UUID
        linked = await clerk_auth.get_or_provision_clerk_user(
            db,
            {"sub": clerk_id_verified, "email": existing_email, "email_verified": True},
            cfg,
        )
        assert linked.id == local_user_id
        assert linked.clerk_user_id == clerk_id_verified

        # Brand-new Clerk user gets unusable sentinel password hash
        new_email = f"clerk-fresh-{suffix}@example.com"
        created = await clerk_auth.get_or_provision_clerk_user(
            db,
            {"sub": clerk_id_new, "email": new_email, "email_verified": True, "name": "Fresh Clerk"},
            cfg,
        )
        assert created.clerk_user_id == clerk_id_new
        assert created.full_name == "Fresh Clerk"
        assert created.password_hash.startswith("!clerk!")
        assert not verify_password("anything", created.password_hash)

        # Cleanup
        await db.delete(linked)
        await db.delete(created)
        await db.commit()
