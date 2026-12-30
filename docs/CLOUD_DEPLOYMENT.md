# SpendGuard AI — Cloud Deployment Guide

This guide deploys **SpendGuard AI** using the production cloud architecture wired into this repository:

- **Frontend:** Cloudflare Pages (`web/`)
- **Backend API & Worker:** Render (`render.yaml` Blueprint)
- **Database:** Supabase PostgreSQL (SSL + PgBouncer pooler supported automatically)
- **Object Storage:** Cloudflare R2 (S3-compatible, optional client-side Fernet encryption + `AES256` SSE)
- **Rate-Limit Cache (optional):** Upstash Redis (`rediss://` TLS, graceful fallback if omitted)
- **Ollama:** Local development **only** (production config rejects loopback `ollama_base_url`)

```mermaid
flowchart LR
  User["Browser / Mobile App"] --> CF["Cloudflare Pages (web/)"]
  CF -->|"HTTPS + VITE_API_BASE_URL"| API["Render Web Service (spendguard-api)"]
  API -->|"SSL / PgBouncer :6543"| DB["Supabase PostgreSQL"]
  API -->|"S3v4 + Fernet"| R2["Cloudflare R2 Bucket"]
  API -.->|"Optional rediss://"| Redis["Upstash Redis"]
  Worker["Render Background Worker (spendguard-worker)"] -->|"FOR UPDATE SKIP LOCKED"| DB
  Worker -->|"S3v4 + Fernet"| R2
```

---

## 1. Supabase PostgreSQL

1. Create a new Supabase project in a region close to your Render services (e.g. Singapore).
2. Open **Connect → Transaction pooler** (port `6543`) and copy the connection URI:
   ```
   postgres://postgres.<ref>:<PASSWORD>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require&pgbouncer=true
   ```
3. You do **not** need to rewrite the URL scheme or query params — [database.py](../backend/app/database.py) and [alembic/env.py](../backend/alembic/env.py) automatically:
   - Normalize `postgres://` / `postgresql://` → `postgresql+asyncpg://`
   - Convert `sslmode=require` to an asyncpg SSL context
   - Set `statement_cache_size=0` for PgBouncer transaction poolers (`:6543` / `pgbouncer=true`)

## 2. Cloudflare R2 Bucket

1. In Cloudflare Dashboard → **R2 Object Storage**, create a private bucket (e.g. `spendguard-receipts-prod`).
2. Under **Manage R2 API Tokens**, create an **Object Read & Write** token scoped strictly to that bucket.
3. Save:
   - `S3_ENDPOINT_URL`: `https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com`
   - `S3_BUCKET`: `spendguard-receipts-prod`
   - `S3_REGION`: `auto`
   - `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`
4. Generate a **Fernet encryption key** for client-side encryption at rest (use the **same** value on both `spendguard-api` and `spendguard-worker`):
   ```bash
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

## 3. Upstash Redis (Optional)

1. Create an Upstash Redis database in the same region as Render.
2. Copy the TLS URL (`rediss://default:<token>@<host>:6379`) into `REDIS_URL` on `spendguard-api`.
3. If omitted or temporarily unreachable, [middleware.py](../backend/app/middleware.py) falls back cleanly to in-memory sliding-window rate limiting.

## 4. Render API & Background Worker (`render.yaml`)

1. In Render Dashboard → **New → Blueprint**, connect `https://github.com/bhzcode1/SpendGuard-AI`.
2. Render reads [render.yaml](../render.yaml) and provisions:
   - `spendguard-api` (runs `alembic upgrade head` via `preDeployCommand`, health check `/health/ready`, `ENABLE_EMBEDDED_WORKER=false`)
   - `spendguard-worker` (runs `python -m app.worker`)
3. Fill in all `sync: false` secrets on **both** services:
   - `DATABASE_URL`, `STORAGE_ENCRYPTION_KEY`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`
   - **Important:** Copy the auto-generated `SECRET_KEY` from `spendguard-api` into `spendguard-worker` so both share the same key.
   - `CORS_ORIGINS`: your exact Cloudflare Pages URL (e.g. `https://spendguard-ai.pages.dev`) — never `*`.
   - `REDIS_URL`: optional Upstash `rediss://` URL.
   - `CLERK_ISSUER`, `CLERK_SECRET_KEY`, `CLERK_AUTHORIZED_PARTIES`: optional if using Clerk.
4. Deploy and confirm `https://<your-api>.onrender.com/health/ready` returns:
   ```json
   { "status": "ready", "database": "ok", "storage": "s3", "storage_writable": true, "redis": "ok" }
   ```
   *(If `REDIS_URL` is unset, `"redis": "disabled"` is expected.)*

## 5. Cloudflare Pages (`web/`)

1. In Cloudflare Dashboard → **Workers & Pages → Create → Connect to Git**, select `SpendGuard-AI`.
2. Build settings:
   - **Root directory:** `web`
   - **Build command:** `npm run build`
   - **Build output directory:** `dist`
   - **Environment variables:**
     - `VITE_API_BASE_URL` = `https://<your-api>.onrender.com`
     - `VITE_CLERK_PUBLISHABLE_KEY` = `pk_live_...` *(optional)*
3. [web/public/_redirects](../web/public/_redirects) and [web/public/_headers](../web/public/_headers) are copied automatically into `dist/` for SPA routing and security headers.
   - If you use a custom API domain (not `*.onrender.com`), update `connect-src` in `web/public/_headers`.

## 6. Final Production Go-Live Checklist

- [ ] Supabase `DATABASE_URL` configured on **both** `spendguard-api` and `spendguard-worker`
- [ ] Alembic `preDeployCommand` succeeded (`c7f1a9d3e204` or newer)
- [ ] Cloudflare R2 bucket is **private** (no public bucket access) and `S3_*` + identical `STORAGE_ENCRYPTION_KEY` set on **both** services
- [ ] `LLM_PROVIDER=none` (Ollama disabled in cloud production)
- [ ] `ENABLE_EMBEDDED_WORKER=false` on `spendguard-api` (worker runs separately)
- [ ] `COOKIE_SAMESITE=none` + `COOKIE_SECURE=true` set on `spendguard-api` for cross-origin auth cookies
- [ ] `CORS_ORIGINS` matches exact Cloudflare Pages / custom domain origins (no wildcard `*`)
- [ ] `METRICS_TOKEN` set; `/metrics` returns `401` without bearer token
- [ ] `GET /health/ready` returns `status: "ready"`, `database: "ok"`, `storage: "s3"`, `storage_writable: true`
- [ ] Register a test account on Cloudflare Pages, upload a receipt image/PDF, verify OCR runs via `spendguard-worker`, preview the original file from R2, and confirm account deletion removes the R2 object cleanly
- [ ] Enable Supabase automated backups / PITR and verify restore procedure
- [ ] Note known advisory: `pillow 13.0.0` (`CVE-2026-137940`, documented in `docs/SECURITY.md`) — upgrade once upstream releases a patched version
