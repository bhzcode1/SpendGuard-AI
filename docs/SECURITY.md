# SpendGuard AI — Security, Privacy & Reliability Audit

## Security Controls Implemented & Verified

| Control | Implementation | Verification |
|---|---|---|
| Password Hashing | Argon2id (`time_cost=2`, `memory_cost=32MB`, `parallelism=2`) + auto-rehash | Tested in `auth.py` |
| Session & Token Security | 15-min HS256 JWT access tokens + 30-day opaque refresh tokens stored as SHA-256 hashes with **family reuse detection** | Automated reuse test revokes full token family (`401`) |
| Multi-Tenant Isolation | Every query filters by `user_id = current_user.id`; cross-user access returns `404` (prevents existence oracle) | Automated IDOR test (`test_api_integration.py`) |
| File Upload Hardening | Magic-byte MIME verification (rejects EXE/binary spoofing), 20 MB limit, randomized UUID keys, path-traversal `relative_to` check, `0600` file permissions, `nosniff` download header | Automated malware spoof test (`400`) |
| Encryption at Rest | Optional Fernet symmetric blob encryption (`STORAGE_ENCRYPTION_KEY`) for stored original invoices | Supported in `storage.py` |
| SSRF Protection | IMAP email import restricted to explicit `IMAP_ALLOWED_HOSTS` allowlist | Automated `169.254.169.254` rejection test (`400`) |
| PII Protection on Cloud LLM | Emails, phones, card numbers, and Indian PAN numbers redacted before any optional Tier 2 LLM call | Automated redaction test (`test_ai_engine.py`) |
| Rate Limiting | Sliding-window per-IP limiter (`20/min` on login/register, `120/min` general API) with `Retry-After` | Active in `middleware.py` |
| Security Headers | `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `HSTS` (on HTTPS) | Verified on `/health/ready` |
| Audit Logging | Append-only `audit_logs` table covering register, login, failed login, token reuse, upload, edit, verify, export, delete | Active & viewable in Settings |
| Privacy Portability & Erasure | `GET /api/v1/account/export` (full JSON); `DELETE /api/v1/account/me` (cascading DB + physical blob directory removal) | Automated E2E test |
| Mobile Hardening | `android:allowBackup="false"`, minimal CAMERA/INTERNET permissions, explicit iOS usage descriptions | Verified in manifests |
| Secrets Hygiene | Strict `.gitignore` excludes `.env`, keys, storage blobs, receipts, SQLite DBs; production rejects weak/default `SECRET_KEY` | Verified in `config.py` |

## Remaining Production Hardening Recommendations
- Terminate TLS at a reverse proxy (Caddy / Cloudflare / AWS ALB) and enforce HTTPS redirects.
- Enable `STORAGE_ENCRYPTION_KEY` (Fernet) or migrate `StorageBackend` to AWS S3 / GCS with KMS encryption.
- Configure `REDIS_URL` when running multiple API replicas to share distributed rate-limiting state.
- On mobile, upgrade token persistence to `flutter_secure_storage` (Android Keystore / iOS Keychain) and encrypted SQLite (`sqlcipher`) before App Store / Play Store release.
