#!/usr/bin/env bash
# SpendGuard AI — Automated PostgreSQL & Receipt Storage Backup Script
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_URL="${DATABASE_URL:-postgresql://spendguard:spendguard_dev_pw@127.0.0.1:5432/spendguard}"
STORAGE_DIR="${STORAGE_LOCAL_PATH:-./backend/storage}"

mkdir -p "$BACKUP_DIR"

echo "[1/2] Backing up PostgreSQL database..."
pg_dump "$DB_URL" | gzip > "${BACKUP_DIR}/spendguard-db-${TIMESTAMP}.sql.gz"

echo "[2/2] Backing up immutable receipt storage..."
if [ -d "$STORAGE_DIR" ]; then
  tar -czf "${BACKUP_DIR}/spendguard-storage-${TIMESTAMP}.tar.gz" -C "$STORAGE_DIR" .
fi

echo "Backup complete:"
ls -lh "${BACKUP_DIR}"/*"${TIMESTAMP}"*
