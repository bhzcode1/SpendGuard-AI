# SpendGuard AI — Deployment & Operations Guide

> **Note:** This repository provides **deployment-ready** Dockerfiles, Docker Compose orchestration, Alembic migrations, Nginx config, backup scripts, and GitHub Actions CI. No paid cloud infrastructure has been provisioned or published publicly from this session.

## 1. Docker Compose Deployment (Recommended Self-Host)

```bash
# 1. Generate strong secrets
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"

# 2. Optional: enable at-rest invoice encryption
# export STORAGE_ENCRYPTION_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"

# 3. Validate compose config & launch full stack (Postgres 16, Redis 7, migrations, API, worker, Nginx web)
docker compose config
docker compose up -d --build
```

Services exposed locally:
- Web SPA + API proxy: `http://localhost:8080`
- FastAPI OpenAPI docs: `http://localhost:8000/docs`
- Health probes: `http://localhost:8000/health` and `/health/ready`

## 2. Database Migrations

```bash
cd backend
alembic upgrade head
```

Migrations include:
- `e1c7d18f48b6_initial_schema.py` — 12 core tables + tenant-isolated composite indexes
- `a9f2c4e710b3_pg_search_indexes.py` — PostgreSQL `pg_trgm` GIN trigram + `tsvector` full-text search indexes

## 3. Backups & Disaster Recovery

Run nightly via cron:
```bash
chmod +x scripts/backup.sh
BACKUP_DIR=/var/backups/spendguard ./scripts/backup.sh
```

Restore test:
```bash
gunzip -c backups/spendguard-db-<TIMESTAMP>.sql.gz | psql "$DATABASE_URL"
tar -xzf backups/spendguard-storage-<TIMESTAMP>.tar.gz -C /app/storage
```

## 4. Mobile App Builds (Android & iOS)

```bash
cd mobile
flutter pub get
flutter analyze
flutter test

# Android release APK / App Bundle (configure keystore separately)
flutter build apk --release
flutter build appbundle --release

# iOS release archive (requires macOS + Xcode signing)
flutter build ipa --release
```

Configure the backend API endpoint on-device in **Settings → Backend API URL** (defaults to `http://10.0.2.2:8000/api/v1` for Android emulator).
