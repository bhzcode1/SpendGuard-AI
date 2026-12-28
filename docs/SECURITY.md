# SpendGuard AI — Security, Privacy & Reliability Audit

Last audited: 2026-12-27 (Part 3 Step 2).

## Security Controls Implemented & Verified

| Control | Implementation | Verification |
|---|---|---|
| Password Hashing | Argon2id (`time_cost=2`, `memory_cost=32MB`, `parallelism=2`) + auto-rehash | Active in `auth.py` |
| Session & Token Security | 15-min HS256 JWT access tokens (`sub`, `exp`, `iat`, `type` enforced; `alg: none` rejected) + 30-day opaque refresh tokens (SHA-256 hashed) with **family reuse detection**; web uses **HttpOnly, SameSite=Lax, Secure (staging/prod)** `sg_refresh` cookie + in-memory access token (zero `localStorage` tokens) | Automated tests in `test_api_integration.py` & `test_security_negative.py` |
| Password Rotation Revocation | Changing password revokes all active refresh tokens | Verified in `test_security_negative.py` |
| Multi-Tenant Isolation | Every query filters by `user_id = current_user.id`; cross-user access returns `404` (prevents existence oracle) | Verified in `test_api_integration.py` & `test_security_negative.py` |
| File Upload Hardening | Magic-byte MIME verification (rejects ELF/EXE/null-byte spoofing), stream-bounded 20 MB limit (`413`), randomized UUID keys, path-traversal `relative_to` check, `0600` file permissions | Verified in `test_security_negative.py` |
| File Download Isolation | `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox; default-src 'none'`, sanitized `Content-Disposition` filename | Verified in `test_security_negative.py` |
| CSV Formula Injection Defense | Neutralizes leading `=`, `+`, `-`, `@`, `\t`, `\r` via `_csv_safe` + `nosniff` | Verified in `test_api_integration.py` |
| Encryption at Rest | Fernet encryption for stored original invoices; `STORAGE_ENCRYPTION_KEY` is mandatory in staging/production and optional in development/testing | Enforced by `config.py`; migration covered by `scripts/encrypt_storage_at_rest.py` |
| SSRF Protection | IMAP email import restricted to explicit `IMAP_ALLOWED_HOSTS` allowlist | Automated `169.254.169.254` rejection test (`400`) |
| PII Protection & Log Redaction | Emails, phones, cards, PAN redacted before Tier 2 LLM calls; `structlog` processor redacts `password`, `token`, `authorization`, `cookie`, `api_key`, `raw_text` | Verified in `test_ai_engine.py` & `test_observability.py` |
| Rate Limiting | Sliding-window per-IP limiter (`20/min` on login/register, `120/min` general API) with `Retry-After` | Active in `middleware.py` |
| HTTP & Reverse Proxy Hardening | FastAPI headers (`CSP`, `nosniff`, `DENY`, `Referrer-Policy`, `Permissions-Policy`, `HSTS` on HTTPS); Nginx `server_tokens off`, full headers preserved on `/assets/`, external `/metrics` blocked (`403`) | Verified in `test_observability.py` & `web/nginx.conf` |
| Metrics Protection | `GET /metrics` requires `METRICS_TOKEN` when set and fails closed (`403`) in `staging`/`production` if unset | Verified in `test_observability.py` |
| Audit Logging | Append-only `audit_logs` table covering register, login, failed login, token reuse, password change, upload, edit, verify, export, delete | Active & viewable in Settings |
| Privacy Portability & Erasure | `GET /api/v1/account/export` (full JSON); `DELETE /api/v1/account/me` (cascading DB + physical blob directory removal) | Automated E2E test |
| Mobile Hardening | `flutter_secure_storage` (Android Keystore / iOS Keychain), structured SQLite offline DB, single-flight 401 refresh lock, server logout revocation, `android:allowBackup="false"`, minimal permissions | Verified via `flutter test` |
| Secrets Hygiene | Strict `.gitignore` excludes `.env`, keys, storage blobs, receipts, SQLite DBs; `staging`/`production` startup fails on weak `SECRET_KEY`, default DB password, `DEBUG=true`, or wildcard `CORS_ORIGINS` | Verified in `config.py` & `git ls-files` |

## Automated Dependency Vulnerability Audit (2026-12-27)

### Web (`npm --prefix web audit`)
- **Production dependencies (`--omit=dev`)**: **0 vulnerabilities**.
- **Dev-only dependencies**: 8 advisories in test/build tooling (`vitest@2.1.8`, `@vitest/mocker`, `tinypool`, `vite@6.0.5`, `esbuild`, `jsdom@25.0.1`, `parse5`) — 3 moderate, 2 high, 3 critical (all remediable only via breaking major upgrades `vitest@5.1.2` / `jsdom@31.3.0`). Not shipped in the production Docker image (`web/dist` static bundle).

### Backend (`uvx pip-audit`)
- **`pillow 13.0.0`**: 1 known advisory reported — **`CVE-2026-137940`** (no upstream fix version listed yet by `pip-audit`). Mitigated in depth by:
  - Stream-bounded upload size cap (`STORAGE_MAX_UPLOAD_BYTES`, default 20 MB)
  - Magic-byte MIME verification (`detect_mime_from_bytes`)
  - Image dimension downscaling cap (`OCR_MAX_DIMENSION=2200`)
  - Non-root container execution + sandboxed CSP download headers
- Track upstream Pillow releases and pin the patched version once published.

### Repository Secret Scan
- `git ls-files | grep -E '\.env$|storage/|pem$|key$'` → **0 tracked secrets or receipt files**.

## Remaining Production Hardening Recommendations
- Terminate TLS at a reverse proxy (Caddy / Cloudflare / AWS ALB) and enforce HTTPS redirects.
- For existing installations, stop API/workers, back up storage, and run the documented idempotent Fernet migration before enabling the staging/production startup requirement. Keep the encryption key in a secret manager and maintain a protected backup.
- Configure `REDIS_URL` when running multiple API replicas to share distributed rate-limiting state.
- Set a strong `METRICS_TOKEN` in `staging`/`production` before exposing Prometheus scraping internally.
- Consider encrypted SQLite (`sqlcipher`) on mobile devices if storing high-sensitivity invoices offline.
- Schedule breaking major upgrade of web devDependencies (`vitest` / `jsdom`) in a dedicated maintenance PR.
