# SpendGuard AI

**Production-grade, offline-first Personal Purchase Intelligence & Product Lifecycle Platform.**

SpendGuard AI turns physical receipts, scanned documents, digital PDFs, and email invoices into a searchable, verified, lifecycle-aware ownership vault — across **Web, Android, and iOS**.

## Key Capabilities

- **Tiered AI Document Intelligence** — Zero-OCR fast path for digital PDFs & emails; EXIF/resize/deskew/blur preprocessing + Tesseract 5 OCR for scans; deterministic Tier 0 parser with **Indian GSTIN mod-36 checksum validation**, CGST/SGST/IGST/Cess breakdown, line items, serials, and **zero-fabrication** warranty/return rules; optional PII-redacted Tier 2 cloud LLM escalation with SHA-256 caching and circuit-breaker fallback.
- **Product Lifecycle Intelligence** — Links original purchase invoices, warranties, return deadlines, service visits, and repair bills into one ownership timeline with auto-summed repair spend, grounded replacement insights, and downloadable **Warranty Claim Packets**.
- **SQL-First Personal Purchase Intelligence** — Natural-language questions (*"Where did I buy my laptop?"*, *"How much did I spend on electronics this year?"*, *"Which products have warranties expiring soon?"*) route through a parameterized SQL planner over PostgreSQL `tsvector` + `pg_trgm` GIN indexes — **0 LLM tokens**, sub-25ms, exact citations.
- **Offline-First & Conflict-Safe Sync** — IndexedDB (Web) and local persistent queue (Flutter Mobile) with idempotent uploads, delta pull, optimistic concurrency (`sync_version`), and explicit side-by-side conflict resolution (never silently overwriting edits).
- **Hardened Security & Privacy** — Argon2id hashing, 15m JWT + rotating refresh tokens with **family reuse revocation**, strict multi-tenant `user_id` isolation, magic-byte MIME verification, mandatory Fernet encryption at rest in staging/production (optional in dev/test), SSRF-guarded IMAP import, PII redaction, append-only audit logs, GDPR/DPDP JSON/CSV export, and cascading account erasure.

## Measured Performance Benchmarks (Phase 4)

| Metric | Baseline (Raw OCR + Naive LLM) | Optimized Pipeline | Improvement |
|---|---:|---:|---:|
| Mean Latency (6-doc corpus) | 1,853.4 ms | **335.1 ms** | **5.53× faster** |
| p50 Latency | 2,190.7 ms | **18.9 ms** | **115.9× faster** |
| Throughput | 0.54 docs/s | **2.98 docs/s** | **5.52× higher** |
| Field Exact-Match Accuracy | 93.9% | **97.0%** | **+3.1 pp** |
| LLM Tokens Used | 2,896 | **0** | **100% reduction** |

Full methodology & raw results: [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

## Repository Layout

```text
├── backend/         FastAPI (Python 3.12), PostgreSQL 16, Alembic, AI engine, benchmarks, pytest
├── web/             React 19 + TypeScript + Vite + Vanilla CSS + IndexedDB offline sync
├── mobile/          Flutter 3.50 (Android & iOS) Material 3 app with camera scan & offline queue
├── docs/            ARCHITECTURE.md, BENCHMARKS.md, SECURITY.md, DEPLOYMENT.md, PROGRESS.md
├── scripts/         backup.sh (PostgreSQL + receipt storage backup)
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Quick Start

### Option A: Docker Compose
```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export STORAGE_ENCRYPTION_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
docker compose up -d --build
```

### Option B: Local Development
```bash
# Backend
cd backend && cp .env.example .env
uv venv && source .venv/bin/activate && uv pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# Web
cd web && npm install && npm run dev

# Mobile (Flutter)
cd mobile && flutter pub get && flutter run
```

## Documentation
- [System Architecture & ADRs](docs/ARCHITECTURE.md)
- [AI & Performance Benchmarks](docs/BENCHMARKS.md)
- [Security & Privacy Audit](docs/SECURITY.md)
- [Deployment & Operations Guide](docs/DEPLOYMENT.md)
- [Autonomous Development Progress Log](docs/PROGRESS.md)
