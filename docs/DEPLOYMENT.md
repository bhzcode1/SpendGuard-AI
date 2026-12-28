# SpendGuard AI — Deployment & Operations Guide

> **Note:** This repository provides **deployment-ready** Dockerfiles, Docker Compose orchestration, Alembic migrations, Nginx config, backup scripts, and GitHub Actions CI. No paid cloud infrastructure has been provisioned or published publicly from this session.

## 1. Docker Compose Deployment (Recommended Self-Host)

```bash
# 1. Generate strong secrets
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"

# 2. Required for staging/production: encrypt original invoices at rest
export STORAGE_ENCRYPTION_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
# Store this key in your secret manager and keep a protected offline backup.
# Losing or changing it without re-encrypting the files makes stored invoices unreadable.

# 3. Validate compose config & launch full stack (Postgres 16, Redis 7, migrations, API, worker, Nginx web)
docker compose config
docker compose up -d --build
```

Services exposed locally:
- Web SPA + API proxy: `http://localhost:8080`
- FastAPI OpenAPI docs: `http://localhost:8000/docs`
- Health probes: `http://localhost:8000/health` and `/health/ready`


## 1.1 Existing Receipt Storage Encryption

For an existing installation that has plaintext receipt files, migrate them before enabling the new staging/production startup requirement. Do not skip this step if the storage volume already contains files.

> **Environment file note:** Because `docker-compose.yml` maps `STORAGE_ENCRYPTION_KEY: ${STORAGE_ENCRYPTION_KEY:-}`, storing the key only in `backend/.env` without passing `--env-file backend/.env` will override it with an empty string. Either export `STORAGE_ENCRYPTION_KEY` in your shell or run Compose with `docker compose --env-file backend/.env ...`.

1. Stop the API and worker so no file is written during migration.
2. Take and verify a database and storage backup using the backup procedure below.
3. Set the same `STORAGE_ENCRYPTION_KEY` that will be used by the API and worker.
4. Run a dry run, then apply the migration. The script is mounted read-only into a one-off API container and operates on the same named storage volume:

```bash
docker compose stop api worker

# Dry run: reports files that would be encrypted; changes nothing.
docker compose run --rm --no-deps \
  -v "$PWD/scripts:/migration:ro" api \
  python /migration/encrypt_storage_at_rest.py --root /app/storage

# Apply only after the dry-run counts look correct.
docker compose run --rm --no-deps \
  -v "$PWD/scripts:/migration:ro" api \
  python /migration/encrypt_storage_at_rest.py --root /app/storage --apply

docker compose up -d api worker
```

The migration is idempotent with the same key. It refuses to re-wrap Fernet-looking files that cannot be decrypted, which usually indicates a wrong key or damaged ciphertext. Keep the key stable and backed up; key rotation requires a separate decrypt/re-encrypt operation. Never run the migration without a verified backup.

> **Backup hygiene:** Backups created *before* running this migration contain plaintext invoice files. Once the encrypted deployment is verified, take a fresh encrypted-storage backup and securely purge or encrypt any legacy plaintext backup archives according to your retention policy.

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
