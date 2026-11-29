#!/usr/bin/env bash
# Restore an encrypted backup only to an explicitly allow-listed non-production database.
# Decryption streams directly into pg_restore; no plaintext archive is written to disk.
set -Eeuo pipefail
umask 077

: "${BACKUP_FILE:?Set BACKUP_FILE to the .dump.age backup}"
: "${AGE_IDENTITY:?Set AGE_IDENTITY to the private age identity file}"
: "${PGHOST:?Set PGHOST to the isolated restore host}"
: "${RESTORE_ALLOWED_HOST:?Set RESTORE_ALLOWED_HOST to the exact approved isolated host}"
: "${RESTORE_ENVIRONMENT:?Set RESTORE_ENVIRONMENT=non-production explicitly}"
: "${PGPORT:=5432}"
: "${PGUSER:?Set PGUSER to a least-privilege restore role}"
: "${PGPASSFILE:?Set PGPASSFILE to a protected libpq password file}"
: "${PGDATABASE:?Set PGDATABASE to a NEW isolated restore database}"

command -v age >/dev/null
command -v pg_restore >/dev/null
command -v createdb >/dev/null
command -v psql >/dev/null

[[ "$RESTORE_ENVIRONMENT" == "non-production" ]] || { echo "Refusing restore: RESTORE_ENVIRONMENT must be exactly non-production" >&2; exit 2; }
[[ -n "$RESTORE_ALLOWED_HOST" && "$PGHOST" == "$RESTORE_ALLOWED_HOST" ]] || { echo "Refusing restore: PGHOST does not exactly match RESTORE_ALLOWED_HOST" >&2; exit 2; }
[[ "$PGPORT" =~ ^[0-9]{1,5}$ ]] && (( PGPORT >= 1 && PGPORT <= 65535 )) || { echo "Refusing restore: PGPORT must be between 1 and 65535" >&2; exit 2; }
[[ "$PGDATABASE" =~ ^(trevyqo|qa)_restore_[a-zA-Z0-9_]+$ && ${#PGDATABASE} -le 63 ]] || { echo "Refusing restore: database name must be a valid, at-most-63-character trevyqo_restore_ or qa_restore_ name" >&2; exit 2; }
[[ "$BACKUP_FILE" == *.dump.age && -f "$BACKUP_FILE" && ! -L "$BACKUP_FILE" ]] || { echo "BACKUP_FILE must be a regular .dump.age file, not a symlink" >&2; exit 2; }
[[ -f "$BACKUP_FILE.sha256" && ! -L "$BACKUP_FILE.sha256" ]] || { echo "Backup checksum sidecar is missing or unsafe" >&2; exit 2; }
[[ -f "$AGE_IDENTITY" && ! -L "$AGE_IDENTITY" ]] || { echo "AGE_IDENTITY must be a regular, non-symlink file" >&2; exit 2; }
[[ "$(stat -c %a "$AGE_IDENTITY")" == "600" ]] || { echo "AGE_IDENTITY must have mode 0600" >&2; exit 2; }
[[ -f "$PGPASSFILE" && ! -L "$PGPASSFILE" ]] || { echo "PGPASSFILE must be a regular, non-symlink file" >&2; exit 2; }
[[ "$(stat -c '%a' "$PGPASSFILE")" == "600" ]] || { echo "PGPASSFILE must have mode 0600" >&2; exit 2; }
(cd "$(dirname "$BACKUP_FILE")" && sha256sum --check --status "$(basename "$BACKUP_FILE").sha256") || { echo "Backup checksum validation failed" >&2; exit 1; }

age --decrypt --identity "$AGE_IDENTITY" "$BACKUP_FILE" | pg_restore --list

exists="$(psql --no-password --host="$PGHOST" --port="$PGPORT" \
  --username="$PGUSER" --dbname=postgres --tuples-only --no-align \
  --set=ON_ERROR_STOP=1 --set="target_db=$PGDATABASE" \
  --command="SELECT 1 FROM pg_database WHERE datname = :'target_db'")"
[[ -z "$exists" ]] || { echo "Refusing restore: target database already exists; use a fresh isolated database name" >&2; exit 2; }

createdb --no-password --host="$PGHOST" --port="$PGPORT" \
  --username="$PGUSER" --maintenance-db=postgres "$PGDATABASE"
age --decrypt --identity "$AGE_IDENTITY" "$BACKUP_FILE" |
  pg_restore --no-password --exit-on-error --single-transaction --no-owner --no-acl \
    --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" --dbname="$PGDATABASE"

printf 'Restore completed to isolated database: %s@%s/%s\n' "$PGUSER" "$PGHOST" "$PGDATABASE"
printf 'Next: run Django checks and read-only commerce/ledger audits against this database.\n'
