#!/usr/bin/env bash
# SpendGuard AI — Automated PostgreSQL & Receipt Storage Backup Script
set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_URL="${DATABASE_URL:-postgresql://spendguard:spendguard_dev_pw@127.0.0.1:5432/spendguard}"
STORAGE_DIR="${STORAGE_LOCAL_PATH:-./backend/storage}"

mkdir -p "$BACKUP_DIR"

DB_OUT="${BACKUP_DIR}/spendguard-db-${TIMESTAMP}.sql.gz"
STORAGE_OUT="${BACKUP_DIR}/spendguard-storage-${TIMESTAMP}.tar.gz"

echo "[1/3] Backing up PostgreSQL database..."
pg_dump "$DB_URL" | gzip > "$DB_OUT"
gzip -t "$DB_OUT"

echo "[2/3] Backing up immutable receipt storage..."
if [ -d "$STORAGE_DIR" ]; then
  tar -czf "$STORAGE_OUT" -C "$STORAGE_DIR" .
  tar -tzf "$STORAGE_OUT" >/dev/null
fi

echo "[3/3] Backup verified (mode 0600):"
ls -lh "${BACKUP_DIR}"/*"${TIMESTAMP}"*
