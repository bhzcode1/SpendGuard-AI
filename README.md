# SpendGuard AI

**Production-grade, offline-first Personal Purchase Intelligence & Product Lifecycle Platform.**

SpendGuard AI turns physical receipts, scanned documents, digital PDFs, and email invoices into a searchable, verified, lifecycle-aware ownership vault — with India-first GST validation, zero-fabrication AI extraction, warranty & return tracking, repair ledgers, and SQL-first natural-language purchase intelligence across Web, Android, and iOS.

## Architecture Overview

- **`backend/`** — FastAPI (Python 3.12) modular monolith, PostgreSQL 16 (`tsvector` + `pg_trgm` + `FOR UPDATE SKIP LOCKED` job queue), Alembic migrations, Argon2id + JWT rotating refresh auth, content-addressed secure file storage.
- **`backend/app/ai/`** — Tiered Document Intelligence Engine: EXIF/deskew/contrast preprocessing, digital PDF/EML fast-path, Tesseract OCR, deterministic GST/retail parser (ISO mod-36 GSTIN check), fuzzy duplicate detection, PII-redacted optional cloud LLM escalation with caching & fallback.
- **`backend/benchmarks/`** — Reproducible baseline vs. optimized AI & performance benchmark harness.
- **`web/`** — React 19 + TypeScript + Vite responsive SPA with custom Vanilla CSS design system, IndexedDB offline store, upload queue, conflict resolution, and interactive analytics.
- **`mobile/`** — Flutter 3.50 (Android & iOS) offline-first app with camera receipt scanning, PDF upload, local SQLite persistence, sync queue, and warranty/return reminders.
- **`docs/`** — Architecture specification, ADRs, security model, deployment guide, and development progress log.

## Quick Start (Local Development)

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for system design and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) once finalized for production deployment.

```bash
# 1. Start PostgreSQL (and optional Redis)
docker compose up -d postgres

# 2. Backend
cd backend
cp .env.example .env
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 3. Web App
cd web
npm install
npm run dev

# 4. Mobile App (Flutter)
cd mobile
flutter pub get
flutter run
```

## Documentation
- [System Architecture & ADRs](docs/ARCHITECTURE.md)
- [Autonomous Development Progress Log](docs/PROGRESS.md)
