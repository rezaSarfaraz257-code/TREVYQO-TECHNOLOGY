#!/usr/bin/env bash
# Encrypted, atomic PostgreSQL logical backup. Requires pg_dump, pg_restore, age.
set -Eeuo pipefail
umask 077

: "${PGHOST:?Set PGHOST to the approved PostgreSQL host}"
: "${PGPORT:=5432}"
: "${PGUSER:?Set PGUSER to a least-privilege backup role}"
: "${PGDATABASE:?Set PGDATABASE to the database to back up}"
: "${PGPASSFILE:?Set PGPASSFILE to a protected libpq password file}"
: "${AGE_RECIPIENT:?Set AGE_RECIPIENT to the approved age public recipient}"
: "${BACKUP_DIR:?Set BACKUP_DIR to an encrypted, access-restricted backup mount}"

command -v pg_dump >/dev/null
command -v pg_restore >/dev/null
command -v age >/dev/null
[[ -f "$PGPASSFILE" ]] || { echo "PGPASSFILE does not exist" >&2; exit 2; }
[[ "$(stat -c '%a' "$PGPASSFILE")" == "600" ]] || {
  echo "PGPASSFILE must have mode 0600" >&2
  exit 2
}
mkdir -p "$BACKUP_DIR"
[[ -d "$BACKUP_DIR" && -w "$BACKUP_DIR" ]] || {
  echo "BACKUP_DIR is not writable" >&2
  exit 2
}

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
base="trevyqo-${PGDATABASE}-${stamp}-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
plain="$(mktemp "${TMPDIR:-/tmp}/${base}.XXXXXX.dump")"
plain_verify="${plain}.verify"
encrypted_tmp="$BACKUP_DIR/.${base}.dump.age.partial"
checksum_tmp="$BACKUP_DIR/.${base}.dump.age.sha256.partial"
final="$BACKUP_DIR/${base}.dump.age"
checksum="$final.sha256"
cleanup() {
  rm -f "$plain" "$plain_verify" "$encrypted_tmp" "$checksum_tmp"
}
trap cleanup EXIT INT TERM

pg_dump --no-password --format=custom --no-owner --no-acl \
  --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
  --dbname="$PGDATABASE" --file="$plain"
[[ -s "$plain" ]] || { echo "pg_dump produced an empty archive" >&2; exit 1; }
pg_restore --list "$plain" >/dev/null

age --encrypt --recipient "$AGE_RECIPIENT" --output "$encrypted_tmp" "$plain"
[[ -s "$encrypted_tmp" ]] || { echo "age produced an empty backup" >&2; exit 1; }

# Verify the encrypted artifact decrypts to a valid PostgreSQL archive.
age --decrypt --output "$plain_verify" "$encrypted_tmp"
pg_restore --list "$plain_verify" >/dev/null
rm -f "$plain_verify" "$plain"

digest="$(sha256sum "$encrypted_tmp" | awk '{print $1}')"
printf '%s  %s\n' "$digest" "$(basename "$final")" > "$checksum_tmp"
mv -- "$encrypted_tmp" "$final"
mv -- "$checksum_tmp" "$checksum"
trap - EXIT INT TERM

printf 'Encrypted backup created: %s\n' "$final"
printf 'Checksum created: %s\n' "$checksum"
