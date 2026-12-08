#!/usr/bin/env bash
# Nightly PostgreSQL backup with retention.  Usage: DATABASE_URL=... BACKUP_DIR=/backups RETAIN_DAYS=30 scripts/backup.sh
# Schedule it (cron / Azure Container Apps job / AWS EventBridge) and copy BACKUP_DIR to separate storage.
set -euo pipefail
: "${DATABASE_URL:?DATABASE_URL is required}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETAIN_DAYS="${RETAIN_DAYS:-30}"
PGURL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"   # SQLAlchemy URL -> libpq URL
mkdir -p "$BACKUP_DIR"
FILE="$BACKUP_DIR/project360_$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$FILE.partial"' EXIT
pg_dump --format=custom --no-owner --dbname="$PGURL" --file="$FILE.partial"
pg_restore --list "$FILE.partial" > /dev/null   # fail loudly if the dump is unreadable
mv "$FILE.partial" "$FILE"
find "$BACKUP_DIR" -name 'project360_*.dump' -mtime +"$RETAIN_DAYS" -delete
echo "Backup written: $FILE ($(du -h "$FILE" | cut -f1)); kept ${RETAIN_DAYS} days"
# Restore:  pg_restore --clean --if-exists --no-owner --dbname="$PGURL" "$FILE"
