#!/usr/bin/env bash
# Stream an encrypted PostgreSQL custom-format backup without plaintext archive files.
set -Eeuo pipefail
umask 077

: "${PGHOST:?Set PGHOST to the approved PostgreSQL host}"
: "${PGPORT:=5432}"
: "${PGUSER:?Set PGUSER to a least-privilege backup role}"
: "${PGDATABASE:?Set PGDATABASE to the database to back up}"
: "${PGPASSFILE:?Set PGPASSFILE to a protected libpq password file}"
: "${AGE_RECIPIENT:?Set AGE_RECIPIENT to the approved age public recipient}"
: "${BACKUP_DIR:?Set BACKUP_DIR to an encrypted, access-restricted backup mount}"

[[ "$PGPORT" =~ ^[0-9]{1,5}$ ]] && (( PGPORT >= 1 && PGPORT <= 65535 )) || { echo "PGPORT must be between 1 and 65535" >&2; exit 2; }
[[ "$PGDATABASE" =~ ^[a-zA-Z0-9_]{1,63}$ ]] || { echo "PGDATABASE must be a valid, at-most-63-character PostgreSQL identifier" >&2; exit 2; }
command -v pg_dump >/dev/null
command -v pg_restore >/dev/null
command -v age >/dev/null
[[ -f "$PGPASSFILE" && ! -L "$PGPASSFILE" ]] || { echo "PGPASSFILE must be a regular, non-symlink file" >&2; exit 2; }
[[ "$(stat -c '%a' "$PGPASSFILE")" == "600" ]] || { echo "PGPASSFILE must have mode 0600" >&2; exit 2; }
[[ ! -L "$BACKUP_DIR" ]] || { echo "BACKUP_DIR must not be a symbolic link" >&2; exit 2; }
mkdir -p "$BACKUP_DIR"
[[ -d "$BACKUP_DIR" && -w "$BACKUP_DIR" ]] || { echo "BACKUP_DIR is not a writable directory" >&2; exit 2; }
[[ "$(stat -c '%a' "$BACKUP_DIR")" == "700" ]] || { echo "BACKUP_DIR must have mode 0700" >&2; exit 2; }

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
nonce="$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
base="trevyqo-${PGDATABASE}-${stamp}-${nonce}"
encrypted_tmp="$BACKUP_DIR/.${base}.dump.age.partial"
checksum_tmp="$BACKUP_DIR/.${base}.dump.age.sha256.partial"
final="$BACKUP_DIR/${base}.dump.age"
checksum="$final.sha256"
cleanup() { rm -f "$encrypted_tmp" "$checksum_tmp"; }
trap cleanup EXIT INT TERM

# The backup host needs only the public recipient. Keep the decryption identity
# exclusively in the isolated restore environment; verify decryption there.
pg_dump --no-password --format=custom --no-owner --no-acl \
  --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" --dbname="$PGDATABASE" |
  age --encrypt --recipient "$AGE_RECIPIENT" --output "$encrypted_tmp"

[[ -s "$encrypted_tmp" ]] || { echo "age produced an empty backup" >&2; exit 1; }
digest="$(sha256sum "$encrypted_tmp" | awk '{print $1}')"
printf '%s  %s\n' "$digest" "$(basename "$final")" > "$checksum_tmp"
mv -- "$encrypted_tmp" "$final"
mv -- "$checksum_tmp" "$checksum"
trap - EXIT INT TERM

printf 'Encrypted backup created: %s\n' "$final"
printf 'Checksum created: %s\n' "$checksum"
