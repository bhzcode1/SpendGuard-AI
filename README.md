# Spendly (formerly SpendGuard AI)

**Production-grade, offline-first Personal Purchase Intelligence & Product Lifecycle Platform.**

SpendGuard AI turns physical receipts, scanned documents, digital PDFs, and email invoices into a searchable, verified, lifecycle-aware ownership vault — across **Web, Android, and iOS**.

## Key Capabilities

- **Tiered AI Document Intelligence** — Zero-OCR fast path for digital PDFs & emails; EXIF/resize/deskew/blur preprocessing + Tesseract 5 OCR for scans; deterministic Tier 0 parser with **Indian GSTIN mod-36 checksum validation**, CGST/SGST/IGST/Cess breakdown, line items, serials, corrupt-file graceful handling, and **zero-fabrication** warranty/return rules. Optional **Tier 2 local Ollama** (`qwen2.5:3b` / fallback) or cloud **OpenAI-compatible / Gemini** escalation with targeted-field prompts, singleflight deduplication, PII redaction, SHA-256 `v2` caching, evidence grounding, and per-provider circuit breakers.
- **Product Lifecycle & TCO Intelligence** — Links original purchase invoices, warranties, return deadlines, service visits, and repair bills into one ownership timeline with factual **Total Cost of Ownership** (`/api/v1/intelligence/ownership-cost`), auto-summed repair spend, warranty remaining, and downloadable **Warranty Claim Packets**.
- **SQL-First Personal Purchase Intelligence** — Natural-language questions (*"Where did I buy my laptop?"*, *"How much GST did I pay?"*, *"Who are my top merchants?"*, *"How much have I spent repairing my laptop?"*) route through a parameterized SQL planner over PostgreSQL `tsvector` + `pg_trgm` GIN indexes — **0 LLM tokens**, exact citations, duplicate-excluded aggregates.
- **Offline-First & Conflict-Safe Sync** — Web IndexedDB offline vault/queue and Flutter **SQLite** offline DB (`sqflite`) + **`flutter_secure_storage`** (Android Keystore / iOS Keychain) with idempotent uploads (SAVEPOINT race protection), delta pull, optimistic concurrency (`sync_version`), and explicit side-by-side conflict resolution.
- **Hardened Security & Privacy** — Argon2id hashing, 15m JWT + rotating refresh tokens with **family reuse revocation**, web **HttpOnly `sg_refresh` cookie + in-memory access token** (zero `localStorage` tokens), password-rotation revocation, strict multi-tenant `user_id` isolation, magic-byte MIME verification, stream-bounded 20 MB uploads, sandboxed CSP file downloads, CSV formula defense, optional Fernet encryption at rest, SSRF-guarded IMAP import, PII/secret log redaction, append-only audit logs, and GDPR/DPDP export/erasure.
- **Observability & Operations** — Structured JSON logging (`structlog`) with PII redaction, W3C `traceparent` + `X-Request-ID` propagation, Prometheus/OpenMetrics `GET /metrics` (fail-closed in staging/prod without `METRICS_TOKEN`), enriched `GET /health/ready` (DB latency, storage writability, job queue depth), fenced worker isolation (`ENABLE_EMBEDDED_WORKER=false`), dev/staging/prod env templates, and verified `0600` backup/restore scripts.

## Measured Performance Benchmarks

Measured on Linux x86_64 (4 vCPU, Python 3.12, Tesseract 5.3.4, Poppler 24.02.0, PostgreSQL 16). Full history & methodology: [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

| Metric | Baseline | Optimized (Part 3 Run) | Delta |
|---|---:|---:|---:|
| Total Wall Time (6-doc corpus) | 9,682.2 ms | **2,787.6 ms** | **3.47× faster** |
| p50 Latency | 1,813.6 ms | **30.0 ms** | **60.5× faster** |
| Field Exact-Match Accuracy | 93.9% (31/33) | **97.0% (32/33)** | **+3.1 pp** |
| LLM Tokens Used | 2,896 | **0** | **100% reduction** |
| Peak Python Traced Heap | 0.34 MB | 7.03 MB | Down 60% vs pre-opt 17.59 MB |

Live API latency (PostgreSQL 16, `test_performance_and_edge_cases.py`, 10 iterations, `NullPool`): `health/ready` p50 `49.2ms` (p95 `58.7ms`), `GET /receipts?q=` p50 `50.9ms` (p95 `68.7ms`), `POST /intelligence/ask` p50 `39.9ms` (p95 `157.1ms`), `GET /intelligence/ownership-cost` p50 `45.7ms` (p95 `58.0ms`). Steady-state pooled `/health/ready` DB ping measured `6.31 ms`.

> **Ollama Note:** Live Ollama inference benchmarks are pending because Ollama is not installed on this VM; HTTP contract, JSON validation, fallback model, timeout, and circuit-breaker behaviors are verified via mock-transport tests.

## Repository Layout

```text
├── backend/                  FastAPI (Python 3.12), PostgreSQL 16, Alembic, AI engine, observability, pytest
│   ├── .env.example          Local dev env template
│   ├── .env.staging.example  Staging env template (no secrets)
│   └── .env.production.example Production env template (no secrets)
├── web/                      React 19 + TypeScript + Vite + Vanilla CSS + IndexedDB offline sync + Nginx config
├── mobile/                   Flutter 3.50 (Android & iOS) app with secure storage, SQLite offline DB & feature modules
├── docs/                     ARCHITECTURE.md, OLLAMA.md, BENCHMARKS.md, SECURITY.md, DEPLOYMENT.md, PROGRESS.md
├── scripts/                  backup.sh (mode 0600 + integrity checks) & restore.sh (--verify-only)
├── docker-compose.yml        Production-hardened stack (optional `ollama` profile)
├── docker-compose.dev.yml    Local development override
└── .github/workflows/ci.yml  CI for backend, web, and mobile
```

## Quick Start

### Option A: Docker Compose (Self-Hosted Stack)
```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
# Add `--profile ollama` to also run local Ollama inference
docker compose up -d --build
```
For local development port bindings (`postgres:5432`, `redis:6379`, `DEBUG=true`, console logs):
```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

### Option B: Local Development
```bash
# Backend API (keep embedded worker disabled if running app.worker separately)
cd backend && cp .env.example .env
uv venv && source .venv/bin/activate && uv pip install -e ".[dev]"
alembic upgrade head
ENABLE_EMBEDDED_WORKER=false uvicorn app.main:app --reload --port 8000

# Dedicated background worker (separate terminal)
python -m app.worker

# Web frontend
cd web && npm install && npm run dev

# Mobile (Flutter)
cd mobile && flutter pub get && flutter run
```

## Running Tests

```bash
# Backend (live PostgreSQL 16 + Tesseract required; conftest sets ENVIRONMENT=testing automatically)
cd backend && .venv/bin/ruff check app tests benchmarks && .venv/bin/pytest -v

# Web
cd web && npm run typecheck && npm test && npm run build

# Mobile
cd mobile && flutter analyze --no-fatal-infos && flutter test
```

## Documentation
- [System Architecture & ADRs](docs/ARCHITECTURE.md)
- [Local Ollama AI Setup & Configuration](docs/OLLAMA.md)
- [AI & Performance Benchmarks](docs/BENCHMARKS.md)
- [Security, Privacy & Dependency Audit](docs/SECURITY.md)
- [Deployment, Env Vars & Troubleshooting](docs/DEPLOYMENT.md)
- [Development Progress & Commit Log](docs/PROGRESS.md)
