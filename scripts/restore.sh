#!/usr/bin/env bash
# SpendGuard AI — Safe PostgreSQL & Receipt Storage Restore Script
# Usage: DATABASE_URL=... STORAGE_LOCAL_PATH=... ./scripts/restore.sh <db.sql.gz> [storage.tar.gz]
# Pass --verify-only to validate backup archives without modifying the database or storage.
set -euo pipefail

VERIFY_ONLY=0
if [ "${1:-}" = "--verify-only" ]; then
  VERIFY_ONLY=1
  shift
fi

DB_ARCHIVE="${1:-}"
STORAGE_ARCHIVE="${2:-}"
DB_URL="${DATABASE_URL:-}"
STORAGE_DIR="${STORAGE_LOCAL_PATH:-./backend/storage}"

if [ -z "$DB_ARCHIVE" ] || [ ! -f "$DB_ARCHIVE" ]; then
  echo "Usage: $0 [--verify-only] <spendguard-db-*.sql.gz> [spendguard-storage-*.tar.gz]" >&2
  exit 1
fi

echo "[1/2] Verifying database archive integrity..."
gzip -t "$DB_ARCHIVE"

if [ -n "$STORAGE_ARCHIVE" ]; then
  if [ ! -f "$STORAGE_ARCHIVE" ]; then
    echo "Storage archive not found: $STORAGE_ARCHIVE" >&2
    exit 1
  fi
  echo "[2/2] Verifying storage archive integrity..."
  tar -tzf "$STORAGE_ARCHIVE" >/dev/null
fi

if [ "$VERIFY_ONLY" -eq 1 ]; then
  echo "Archive verification succeeded (no changes applied)."
  exit 0
fi

if [ -z "$DB_URL" ]; then
  echo "ERROR: DATABASE_URL must be set explicitly before restoring." >&2
  exit 1
fi

echo "Restoring PostgreSQL database from $DB_ARCHIVE..."
gunzip -c "$DB_ARCHIVE" | psql -v ON_ERROR_STOP=1 "$DB_URL"

if [ -n "$STORAGE_ARCHIVE" ]; then
  echo "Restoring receipt storage into $STORAGE_DIR..."
  mkdir -p "$STORAGE_DIR"
  tar -xzf "$STORAGE_ARCHIVE" -C "$STORAGE_DIR"
fi

echo "Restore complete. Verify readiness via GET /health/ready."
