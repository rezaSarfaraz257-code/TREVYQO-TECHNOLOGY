# PostgreSQL Backup and Isolated Restore Utilities

These scripts are guarded operator utilities, not a managed backup service. They do not schedule backups, upload to off-site object storage, configure retention, or prove provider-level point-in-time recovery.

## Requirements and operating boundary

Use a dedicated Linux operator host with PostgreSQL client tools (pg_dump, pg_restore, createdb, psql), age, GNU coreutils, and a protected libpq PGPASSFILE. Use least-privilege database roles and an encrypted, access-restricted backup mount. Never put passwords or private keys in command-line arguments or repository files.

**Transport security:** require TLS at the managed PostgreSQL provider and use libpq certificate plus hostname verification for operator connections. Obtain the provider CA from its authenticated control plane, then set `PGSSLMODE=verify-full` and `PGSSLROOTCERT=/path/to/provider-ca.pem` for both backup and restore. Confirm the CA and hostname match the approved provider endpoint. Do not weaken verification to `require`, `prefer`, or `disable` to bypass certificate errors. For Django, configure the provider-supported SSL mode and CA in the server-side database URL/options and verify the effective policy without logging credentials.

The scripts deliberately:
- require a mode-0600, non-symlink password file;
- require an exact mode-0700 backup directory;
- validate PostgreSQL port and identifier bounds;
- encrypt the custom-format dump as a stream, avoiding plaintext archive files on disk;
- publish a SHA-256 sidecar for the final encrypted artifact;
- on restore, verify the checksum and decrypt the artifact into pg_restore --list through a pipe before any database mutation;
- require an explicit non-production restore marker and exact host allow-list;
- reject unsafe or overlong restore database names and refuse existing targets;
- validate the encrypted archive before any database mutation; and
- stream decryption directly into pg_restore rather than writing a plaintext restore archive.

The exact-host and environment checks are operator guardrails, not network isolation. The restore role must have no production privileges, and the target must be a disposable, isolated non-production PostgreSQL instance.

## Encrypted backup

Provision an age recipient (public key) and inject these values from a secret manager or protected operator environment:

~~~bash
export PGHOST="managed-postgres-host"
export PGPORT="5432"
export PGSSLMODE="verify-full"
export PGSSLROOTCERT="/run/secrets/provider-postgres-ca.pem"
export PGUSER="backup_operator"
export PGDATABASE="trevyqo"
export PGPASSFILE="/run/secrets/trevyqo-backup.pgpass"
export AGE_RECIPIENT="age1..."
export BACKUP_DIR="/mnt/encrypted-backups/trevyqo"
chmod 600 "$PGPASSFILE"
mkdir -m 700 -p "$BACKUP_DIR"
bash scripts/qa/backup_postgres_encrypted.sh
~~~

The backup script streams pg_dump through age and writes an encrypted custom-format archive plus checksum sidecar after the encryption pipeline succeeds. It does not have the private age identity and does not validate decryption or archive readability at backup time. The restore script performs checksum validation and decrypts the archive into pg_restore --list before creating the isolated target database. No plaintext archive is written to a temporary file. Keep the mount encrypted at rest and replicate approved backups off-host; this script itself does not provide remote replication or retention.

## Isolated restore

Use a fresh database name beginning with trevyqo_restore_ or qa_restore_, and a disposable PostgreSQL instance. The restore role must not have production access.

~~~bash
export BACKUP_FILE="/mnt/encrypted-backups/trevyqo/backup.dump.age"
export AGE_IDENTITY="/run/secrets/trevyqo-backup.agekey"
export PGHOST="isolated-restore-db.internal"
export RESTORE_ALLOWED_HOST="isolated-restore-db.internal"
export RESTORE_ENVIRONMENT="non-production"
export PGPORT="5432"
export PGSSLMODE="verify-full"
export PGSSLROOTCERT="/run/secrets/provider-postgres-ca.pem"
export PGUSER="restore_operator"
export PGPASSFILE="/run/secrets/trevyqo-restore.pgpass"
export PGDATABASE="trevyqo_restore_20261129"
chmod 600 "$PGPASSFILE" "$AGE_IDENTITY"
bash scripts/qa/restore_postgres_isolated.sh
~~~

The script verifies the checksum and archive, confirms the database does not already exist, creates a new isolated database, and restores in a single transaction. It never drops or overwrites a database. After restore, run Django checks and read-only commerce/ledger audits. Compare expected row counts and financial invariants using an approved non-sensitive validation plan. Record restore duration, archive identity, PostgreSQL version, observed RPO/RTO, and discrepancies.

## Automated verification

Run the Python safety suite, Bash syntax checks, and ShellCheck. The Python suite uses isolated stub executables. It verifies guard behavior, no-overwrite semantics, pipeline failure handling, checksum validation, and streaming behavior. It does not connect to PostgreSQL, prove age interoperability with a real key, establish archive compatibility with a production PostgreSQL version, or count as a live backup/restore drill.

## Remaining operational acceptance

Before production launch, an operator must still configure managed backups/PITR and retention, replicate encrypted backups off-host, execute a real isolated restore with approved credentials, compare ledger/order invariants, and record RPO/RTO. Do not claim disaster-recovery readiness based only on a green script-validation workflow.
