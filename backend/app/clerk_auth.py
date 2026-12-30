"""Clerk RS256 JWKS verification and safe local User linkage/provisioning.

Design guarantees:
- Validates RS256 signature against Clerk JWKS (cached 1h, auto-refreshes on unknown `kid`).
- Enforces `exp`, `iat`, `sub`, optional `iss` (`CLERK_ISSUER`), and optional `azp` allowlist.
- Links an existing local User by email ONLY when Clerk confirms the email is verified,
  preventing account takeover through unverified email collisions.
- Never stores or uses plaintext passwords for Clerk-provisioned users (unusable sentinel hash).
"""

from __future__ import annotations

import secrets
import time
from typing import Any

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import User

_JWKS_CACHE_TTL_SECONDS = 3600.0
_jwks_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def clear_jwks_cache() -> None:
    """Clear in-process JWKS cache (used by tests and rotation hooks)."""
    _jwks_cache.clear()


async def _fetch_jwks(jwks_url: str, *, force_refresh: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    cached = _jwks_cache.get(jwks_url)
    if cached and not force_refresh and (now - cached[0]) < _JWKS_CACHE_TTL_SECONDS:
        return cached[1]

    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(jwks_url)
        resp.raise_for_status()
        data = resp.json()

    if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
        raise jwt.InvalidTokenError("Malformed JWKS response.")

    _jwks_cache[jwks_url] = (now, data)
    return data


def _extract_public_key(jwks: dict[str, Any], kid: str | None) -> Any | None:
    keys = jwks.get("keys", [])
    for jwk in keys:
        if not isinstance(jwk, dict):
            continue
        if (kid is None or jwk.get("kid") == kid) and jwk.get("kty") == "RSA":
            return RSAAlgorithm.from_jwk(jwk)
    return None


async def verify_clerk_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Verify a Clerk RS256 session JWT and return its decoded claims."""
    cfg = settings or get_settings()
    jwks_url = cfg.effective_clerk_jwks_url
    if not jwks_url:
        raise jwt.InvalidTokenError("Clerk JWKS URL is not configured.")

    header = jwt.get_unverified_header(token)
    if header.get("alg") != "RS256":
        raise jwt.InvalidTokenError("Unsupported Clerk token algorithm.")
    kid = header.get("kid")

    jwks = await _fetch_jwks(jwks_url)
    public_key = _extract_public_key(jwks, kid)
    if public_key is None:
        # Unknown key ID may indicate Clerk key rotation — refresh once.
        jwks = await _fetch_jwks(jwks_url, force_refresh=True)
        public_key = _extract_public_key(jwks, kid)
    if public_key is None:
        raise jwt.InvalidTokenError("Signing key not found in Clerk JWKS.")

    decode_kwargs: dict[str, Any] = {
        "algorithms": ["RS256"],
        "options": {"require": ["sub", "exp", "iat"], "verify_aud": False},
        "leeway": 10,
    }
    if cfg.clerk_issuer:
        decode_kwargs["issuer"] = cfg.clerk_issuer.rstrip("/")

    payload = jwt.decode(token, public_key, **decode_kwargs)

    # Enforce authorized party (`azp`) allowlist when configured.
    azp_allow = cfg.clerk_azp_list
    if azp_allow:
        azp = payload.get("azp")
        if not azp or azp not in azp_allow:
            raise jwt.InvalidTokenError("Token authorized party (azp) is not allowed.")

    return payload


async def _fetch_clerk_user_profile(clerk_user_id: str, settings: Settings) -> tuple[str | None, bool, str]:
    """Fetch primary email, verification status, and display name from Clerk Backend API."""
    if not settings.clerk_secret_key:
        return None, False, ""

    url = f"https://api.clerk.com/v1/users/{clerk_user_id}"
    headers = {"Authorization": f"Bearer {settings.clerk_secret_key}"}
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            return None, False, ""
        data = resp.json()

    primary_id = data.get("primary_email_address_id")
    email: str | None = None
    verified = False
    for entry in data.get("email_addresses") or []:
        if not isinstance(entry, dict):
            continue
        if primary_id and entry.get("id") == primary_id:
            email = (entry.get("email_address") or "").lower().strip() or None
            ver = entry.get("verification") or {}
            verified = ver.get("status") == "verified"
            break
    if email is None:
        for entry in data.get("email_addresses") or []:
            if isinstance(entry, dict) and entry.get("email_address"):
                email = str(entry["email_address"]).lower().strip()
                ver = entry.get("verification") or {}
                verified = ver.get("status") == "verified"
                break

    first = str(data.get("first_name") or "").strip()
    last = str(data.get("last_name") or "").strip()
    full_name = " ".join(part for part in (first, last) if part) or str(data.get("username") or "").strip()
    return email, verified, full_name


async def get_or_provision_clerk_user(
    db: AsyncSession,
    claims: dict[str, Any],
    settings: Settings | None = None,
) -> User:
    """Resolve an active local User for verified Clerk JWT claims, linking or provisioning safely."""
    cfg = settings or get_settings()
    clerk_user_id = str(claims["sub"]).strip()
    if not clerk_user_id:
        raise ValueError("Empty Clerk subject.")

    # 1. Fast path: already linked by immutable Clerk user ID.
    result = await db.execute(select(User).where(User.clerk_user_id == clerk_user_id))
    user = result.scalar_one_or_none()
    if user is not None:
        return user

    # 2. Gather email + name from claims (if template includes them) or Clerk Backend API.
    email: str | None = None
    email_verified = False
    full_name = str(claims.get("name") or "").strip()

    claim_email = claims.get("email")
    if isinstance(claim_email, str) and "@" in claim_email:
        email = claim_email.lower().strip()
        email_verified = bool(claims.get("email_verified", False))

    if email is None:
        api_email, api_verified, api_name = await _fetch_clerk_user_profile(clerk_user_id, cfg)
        if api_email:
            email = api_email
            email_verified = api_verified
        if not full_name and api_name:
            full_name = api_name

    # 3. Link existing local user ONLY when Clerk confirms email ownership.
    if email and email_verified:
        existing_res = await db.execute(select(User).where(User.email == email))
        existing = existing_res.scalar_one_or_none()
        if existing is not None:
            existing.clerk_user_id = clerk_user_id
            if not existing.full_name and full_name:
                existing.full_name = full_name[:150]
            await db.commit()
            await db.refresh(existing)
            return existing

    # 4. Provision new local User row (unusable sentinel hash prevents local password login).
    if not email:
        # Synthesize non-routable placeholder only if Clerk neither sent email claim nor secret key.
        email = f"{clerk_user_id.lower()}@clerk.local"

    new_user = User(
        email=email[:255],
        clerk_user_id=clerk_user_id,
        password_hash=f"!clerk!{secrets.token_urlsafe(32)}",
        full_name=(full_name or email.split("@", 1)[0])[:150],
        is_active=True,
    )
    db.add(new_user)
    try:
        await db.commit()
        await db.refresh(new_user)
        return new_user
    except IntegrityError:
        await db.rollback()
        retry = await db.execute(select(User).where(User.clerk_user_id == clerk_user_id))
        linked = retry.scalar_one_or_none()
        if linked is not None:
            return linked
        raise
