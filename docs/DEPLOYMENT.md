# SpendGuard AI — Deployment, Configuration & Operations Guide

> **Deployment Status:** This repository is **deployment-ready** (Dockerfiles, hardened Compose + dev override, Alembic migrations, Nginx CSP/security config, observability, verified backup/restore scripts, and GitHub Actions CI). No paid cloud infrastructure has been provisioned or published publicly from this session.

## 1. Environment Separation

| Environment | Template | Notes |
|---|---|---|
| Development | `backend/.env.example` + `docker-compose.dev.yml` | Exposes Postgres/Redis on `127.0.0.1`, `DEBUG=true`, console logs. |
| Staging | `backend/.env.staging.example` | Enforces strong `SECRET_KEY`, non-default DB password, explicit `CORS_ORIGINS`, JSON logs, `METRICS_TOKEN` for `/metrics`. |
| Production | `backend/.env.production.example` | Same invariants plus `DEBUG=false`, Fernet `STORAGE_ENCRYPTION_KEY`, dedicated `python -m app.worker` replicas, TLS termination at reverse proxy. |

Key environment variables (validated at startup by `backend/app/config.py`):

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | `development` / `testing` / `staging` / `production`. |
| `SECRET_KEY` | dev-only | Must be `>=32` random chars in `staging`/`production`. |
| `DATABASE_URL` | local PG | Async SQLAlchemy URL (`postgresql+asyncpg://...`). Rejects `spendguard_dev_pw` in `staging`/`production`. |
| `ENABLE_EMBEDDED_WORKER` | `false` | Keep `false` in API replicas; run `python -m app.worker` separately. |
| `WORKER_CONCURRENCY` | `2` | Bounded concurrent jobs per worker process. |
| `STORAGE_ENCRYPTION_KEY` | `""` | Optional valid Fernet key for at-rest receipt encryption. |
| `LLM_PROVIDER` | `none` | `none`, `ollama`, `openai_compatible`, or `gemini`. |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://127.0.0.1:11434` / `qwen2.5:3b` | Local Ollama endpoint, model, and optional `OLLAMA_FALLBACK_MODEL`. |
| `LLM_API_KEY` / `LLM_MODEL` | `""` | Required only when using optional cloud providers. |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | `structlog` level and `json` or `console` format. |
| `METRICS_TOKEN` | `""` | Required in `staging`/`production` to scrape `GET /metrics` (fails closed with `403` if unset). |

## 2. Docker Compose Deployment (Self-Hosted)

```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export METRICS_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
# Optional at-rest invoice encryption:
# export STORAGE_ENCRYPTION_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"

# Validate and start full stack (Postgres 16, Redis 7, migrate, api, worker, nginx web)
docker compose config --quiet
docker compose up -d --build

# Optional: include local Ollama container
docker compose --profile ollama up -d --build
```

Exposed endpoints:
- Web SPA + API proxy: `http://localhost:8080` (Nginx blocks external `/metrics` with `403`)
- API OpenAPI docs: `http://127.0.0.1:8000/docs`
- Probes: `GET /health` and `GET /health/ready` (DB latency, storage writability, job queue depth)
- Metrics (internal): `GET /metrics` (Prometheus text) and `GET /metrics?format=json`

## 3. Database Migrations

```bash
cd backend && alembic upgrade head
```

Applied Alembic revisions (head: `b4d8e1a2c901`):
- `e1c7d18f48b6_initial_schema.py` — 12 core tables + tenant-isolated composite indexes
- `a9f2c4e710b3_pg_search_indexes.py` — PostgreSQL `pg_trgm` GIN trigram + `tsvector` full-text search indexes
- `b4d8e1a2c901_job_fencing_locked_by.py` — Worker ownership fencing (`jobs.locked_by`) + index

## 4. Backups & Disaster Recovery (Verified Locally)

```bash
# Nightly backup (writes mode 0600 archives and verifies gzip/tar integrity)
BACKUP_DIR=/var/backups/spendguard DATABASE_URL="postgresql://..." ./scripts/backup.sh

# Non-destructive archive verification
./scripts/restore.sh --verify-only backups/spendguard-db-<TS>.sql.gz backups/spendguard-storage-<TS>.tar.gz

# Full restore
DATABASE_URL="postgresql://..." STORAGE_LOCAL_PATH=/app/storage \
  ./scripts/restore.sh backups/spendguard-db-<TS>.sql.gz backups/spendguard-storage-<TS>.tar.gz
```

## 5. Ollama & Cloud AI Configuration
See [`docs/OLLAMA.md`](OLLAMA.md) for installing Ollama, pulling `qwen2.5:3b` / `qwen2.5:1.5b`, fallback configuration, and verifying via `GET /api/v1/intelligence/ai-status`.

## 6. Mobile App Builds (Android & iOS)

```bash
cd mobile
flutter pub get
flutter analyze --no-fatal-infos
flutter test

# Android release artifacts (configure signing keystore separately)
flutter build apk --release
flutter build appbundle --release

# iOS release archive (requires macOS + Xcode signing)
flutter build ipa --release
```

## 7. Troubleshooting

- **`SECRET_KEY` / `DATABASE_URL` validation error on startup**: Expected in `staging`/`production` when defaults/placeholders remain. Supply strong random values and explicit `CORS_ORIGINS` without `*`.
- **`GET /metrics` returns `403` or `401`**: In `staging`/`production`, set `METRICS_TOKEN` and send `Authorization: Bearer <token>` or `X-Metrics-Token: <token>`.
- **Jobs stuck in `running`**: The worker automatically runs `recover_stale_jobs` every 30 s to requeue expired leases or dead-letter jobs that reached `JOB_MAX_ATTEMPTS`.
- **AI Status shows `reachable: false` for Ollama**: Confirm Ollama is running at `OLLAMA_BASE_URL` and the configured model is pulled (`ollama pull qwen2.5:3b`). Tier 0 deterministic extraction continues working automatically even when Ollama is offline.
- **Flutter 3.50 info hints on `material.dart`**: `package:flutter/material.dart` emits a deprecation info hint on Flutter 3.50+; kept intentionally for broader SDK compatibility. Run `flutter analyze --no-fatal-infos` (matches CI).
