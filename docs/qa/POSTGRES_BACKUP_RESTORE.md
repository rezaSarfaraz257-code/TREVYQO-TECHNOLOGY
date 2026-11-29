# PostgreSQL Backup and Isolated Restore Utilities

These scripts are operator tools, not a backup service. They do not schedule backups, upload to object storage, configure retention, or prove provider-level point-in-time recovery.

## Dependencies

Linux operator host with PostgreSQL client tools (`pg_dump`, `pg_restore`, `createdb`, `psql`), `age`, GNU coreutils, and a protected `PGPASSFILE`. Use a least-privilege database role and a dedicated encrypted backup mount with restricted access.

## Encrypted backup

Provision an age recipient (public key) and inject the following values from a secret manager or protected operator environment. Never place passwords or private keys in shell arguments or repository files.

```bash
export PGHOST="managed-postgres-host"
export PGPORT="5432"
export PGUSER="backup_operator"
export PGDATABASE="trevyqo"
export PGPASSFILE="/run/secrets/trevyqo-backup.pgpass"
export AGE_RECIPIENT="age1..."
export BACKUP_DIR="/mnt/encrypted-backups/trevyqo"
chmod 600 "$PGPASSFILE"
bash scripts/qa/backup_postgres_encrypted.sh
```

The script creates a custom-format PostgreSQL archive, validates it with `pg_restore --list`, encrypts it with age, decrypts the result to a private temporary file for a second archive validation, and publishes the encrypted archive and SHA-256 sidecar. The plaintext temporary files are removed on normal exit and handled signals; a forced host/power loss can leave temporary plaintext behind, so use an encrypted ephemeral volume and an operator cleanup policy. The backup directory must itself have restrictive permissions and encryption at rest.

## Isolated restore

Restore is intentionally guarded. The operator must explicitly declare the target environment and provide an exact host allow-list value. Use a disposable non-production PostgreSQL instance and a fresh database name with the `trevyqo_restore_` or `qa_restore_` prefix.

```bash
export BACKUP_FILE="/mnt/encrypted-backups/trevyqo/backup.dump.age"
export AGE_IDENTITY="/run/secrets/trevyqo-backup.agekey"
export PGHOST="isolated-restore-db.internal"
export RESTORE_ALLOWED_HOST="isolated-restore-db.internal"
export RESTORE_ENVIRONMENT="non-production"
export PGPORT="5432"
export PGUSER="restore_operator"
export PGPASSFILE="/run/secrets/trevyqo-restore.pgpass"
export PGDATABASE="trevyqo_restore_20261129"
chmod 600 "$PGPASSFILE" "$AGE_IDENTITY"
bash scripts/qa/restore_postgres_isolated.sh
```

The script verifies the sidecar checksum, decrypts and validates the archive, refuses an existing target database, creates a new isolated database, and restores in a single transaction. It never drops or overwrites a database. The exact-host comparison and environment marker are operator guardrails, not a substitute for network isolation or credentials that have no production privileges. The restore role must not have access to production. Do not reuse production credentials.

After restore, run Django checks and read-only commerce/ledger audits against the restored database. Compare expected row counts and key financial invariants using an approved non-sensitive validation plan. Record restore duration, archive identity, PostgreSQL version, RPO/RTO observations, and any discrepancies. Never run this restore script against production.

## Automated safety tests

`python3 scripts/qa/test_operations_scripts.py` runs local guard tests using stub executables. It proves that the wrapper rejects unsafe environment, host, and database-name values before database mutation commands are invoked. It does not connect to PostgreSQL, prove archive interoperability, or count as a backup/restore drill.

The dedicated GitHub Actions workflow runs these safety tests, Bash syntax checks, and ShellCheck. A green workflow validates the scripts, not a live backup or recovery operation.
