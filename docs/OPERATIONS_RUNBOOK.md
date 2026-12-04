# TREVYQO Operations, Deployment & Recovery Runbook

## 1. Purpose and release boundary

This runbook defines the minimum repeatable operating procedure for deploying and recovering the TREVYQO marketplace. It complements the Phase 6 and Phase 10 engineering notes; it does not replace provider contracts, a security assessment, or legal/accounting approval.

**Current release posture: pre-launch.** A green CI run, a healthy HTTP endpoint, or a successful readiness command is not proof that the complete service is production-ready. Keep HesabPay in sandbox mode and keep `HESABPAY_LIVE_PAYMENTS_ENABLED=false`. This repository does not authorize live payment capture, refunds, payouts, transfers, custody, or token issuance.

## 2. Architecture and service boundaries

Use the existing modular-monolith architecture until measured load or team boundaries justify a different topology:

- **React/Vite frontend:** static assets served over HTTPS. Only public API base URLs may be included in frontend build variables. Never put provider credentials, database URLs, cloud secrets, or signing keys in `VITE_*` variables.
- **Django REST API:** owns identity, listing, order, payment-state, delivery authorization, and financial business rules. The API is the only trusted application boundary.
- **Managed PostgreSQL:** authoritative store for identity, listings, orders, payment attempts/events, delivery metadata, audit records, and ledger journals.
- **Private S3-compatible object storage:** stores private digital deliverables. The bucket must not be public; downloads must remain authorized through the API.
- **ClamAV scanner process:** a separate scheduled/worker process. Do not run long malware scans inside HTTP request workers.
- **HesabPay adapter:** external provider boundary. Browser redirects are not payment evidence; verified provider callbacks and controlled reconciliation are the trusted evidence paths.

Do not introduce Kubernetes, microservices, message brokers, or a custom blockchain solely for launch. A single API service, static frontend, managed PostgreSQL, private object storage, and a separately scheduled scanner are the current proportionate topology.

## 3. Environment configuration contract

Inject secrets through the hosting platform's secret manager. Do not commit production `.env` files or paste secret values into tickets, logs, PRs, or frontend configuration.

### Django and database

| Variable | Local development | Production |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings` | `config.settings` |
| `DJANGO_SECRET_KEY` | unique local random value | strong unique secret from secret manager |
| `DJANGO_DEBUG` | `true` | `false` |
| `DJANGO_ALLOWED_HOSTS` | localhost/127.0.0.1 | explicit API hostnames; empty and `*` are rejected |
| `SECURE_SSL_REDIRECT` | not applied in DEBUG mode | must remain `true` |
| `SECURE_HSTS_SECONDS` | not applied in DEBUG mode | must be greater than `0`; default is one year |
| `DATABASE_URL` | local PostgreSQL or SQLite fallback | managed PostgreSQL TLS connection |

Production startup now fails closed if `DJANGO_ALLOWED_HOSTS` is empty or contains `*`, `SECURE_SSL_REDIRECT` is disabled, or `SECURE_HSTS_SECONDS` is zero/negative. The CI production-settings check exercises the valid production configuration; unit tests cover each rejected configuration. Production must not use the example Django secret, SQLite, wildcard allowed hosts, or a developer workstation database. Restrict database network access to the application and authorized operator paths. Use separate credentials for application runtime, migrations/administration, and backup jobs where the hosting provider supports them.

Keep HSTS enabled over HTTPS, but do not set `SECURE_HSTS_PRELOAD=true` merely to silence a deployment warning. Browser preload submission is a separate domain-level commitment: first verify that every affected subdomain supports HTTPS, assess rollback implications, and obtain approval from the domain owner.

### Frontend

- Set `VITE_API_BASE_URL` to the public HTTPS API base URL at build time.
- Treat every `VITE_*` value as public and inspect the built bundle for accidental secrets.
- Configure the exact frontend origin in backend CORS settings; do not use wildcard origins with credentialed browser requests.

### Private storage and malware scanning

Production requires:

- Keep `PRIVATE_ASSET_STORAGE_BACKEND=disabled` until a private bucket, least-privilege credentials, and the deployed access-control round trip have been verified. The production default is fail-closed `disabled`; the service may run without digital delivery, but asset operations remain unavailable.
- After the private storage acceptance checks pass, set `PRIVATE_ASSET_STORAGE_BACKEND=s3` and `PRIVATE_ASSET_STORAGE_BUCKET` to a dedicated private bucket.
- Set `PRIVATE_ASSET_STORAGE_REGION` for AWS S3, or an HTTPS `PRIVATE_ASSET_STORAGE_ENDPOINT_URL` for a compatible provider.
- `PRIVATE_ASSET_STORAGE_PATH_STYLE=true` only when the selected provider requires it.
- For Cloudflare R2, use `PRIVATE_ASSET_STORAGE_REGION=auto`, `PRIVATE_ASSET_STORAGE_ENDPOINT_URL=https://<Cloudflare-account-id>.r2.cloudflarestorage.com`, `PRIVATE_ASSET_STORAGE_PATH_STYLE=false`, and `PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION=false`. Inject `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` as backend-only secrets from a bucket-scoped R2 API token. R2 manages encryption at rest; disabling the AWS-specific `ServerSideEncryption: AES256` request header avoids sending an unsupported S3 parameter. Do not put the account ID or bucket credentials in frontend variables.
- Cloud credentials or workload identity injected server-side with least-privilege access to the required bucket/prefix only.
- `CLAMDSCAN_BINARY` and `CLAMAV_SCAN_TIMEOUT_SECONDS` matching the installed scanner runtime.

Block public access and public ACLs at the bucket policy level. Require TLS and server-side encryption. Enable versioning and provider-supported backup/retention controls. A successful application storage probe does not prove bucket policy, encryption, lifecycle, or disaster-recovery configuration.

Run the scanner as a separate bounded process:

```bash
python manage.py scan_digital_assets --limit 100
```

Use a scheduler/worker with single-flight or explicitly bounded concurrency. Alert on stale pending/scanning assets, scanner failures, old virus definitions, and quarantine growth. Validate clean-file, EICAR, digest-mismatch, missing-object, and timeout behavior in an isolated non-production environment before launch.

### HesabPay

Keep these server-side and use sandbox values only:

- `HESABPAY_ENVIRONMENT=sandbox`
- `HESABPAY_API_KEY`
- `HESABPAY_MERCHANT_ACCOUNT_NUMBER`
- `HESABPAY_VERIFIED_DOMAIN`, `HESABPAY_SUCCESS_URL`, and `HESABPAY_FAILURE_URL` as required by the verified provider setup.
- `HESABPAY_LIVE_PAYMENTS_ENABLED=false`

Do not infer production provider endpoints, credentials, callback signatures, or merchant settlement behavior. Complete provider onboarding and confirm the current integration contract directly with HesabPay. Do not enable live mode as part of routine deployment.

Refund execution is implemented behind the backend-only `HESABPAY_REFUNDS_ENABLED` gate and is restricted to `HESABPAY_ENVIRONMENT=sandbox`. Keep the gate false until the sandbox merchant key, merchant account, exact successful transaction status, and received-amount matching mode are configured and a provider end-to-end test is recorded. An uncertain refund must be reconciled through the provider transaction history; never repeat the refund request automatically. See [HesabPay Refund Safety and Operations](HESABPAY_REFUND_SAFETY.md).

Refund requests and staff approvals are not provider refunds. The sandbox-only execution path is implemented but remains disabled by default. A provider-confirmed sandbox refund and a separate live-payment approval are still required before any production refund capability can be considered. See [HesabPay Refund Safety and Operations](HESABPAY_REFUND_SAFETY.md) for the provider contract and recovery procedure.

## 4. Pre-deployment checklist

Before every release:

1. Confirm the intended commit SHA and that the PR is reviewed and merged into the deployment branch.
2. Confirm the Quality workflow has completed successfully for that exact commit.
3. Review dependency and security alerts; do not suppress a failing check merely to unblock deployment.
4. Verify the deployment environment has the required variables without printing secret values.
5. Verify production uses `DJANGO_DEBUG=false`, exact `DJANGO_ALLOWED_HOSTS`, HTTPS, and PostgreSQL. Keep private storage `disabled` (fail-closed) until the R2/S3 acceptance evidence is recorded; enable the private S3 backend only after that gate passes.
6. Verify database backup automation and retention are enabled at the provider.
7. Verify the scanner runtime is deployed separately and its definition-update process is healthy.
8. Verify the payment environment remains sandbox and the live-payment gate remains false.
9. Confirm a rollback target and an operator who can execute it.
10. Record the release decision and any accepted limitations.

Recommended pre-deployment checks from `Backend/`:

```bash
python manage.py check
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
```

Run migrations as a controlled release step, not concurrently from every web worker. Review the migration plan before applying it. Take/verify a database backup before schema changes.

## 5. Runtime checks and their limits

### HTTP health endpoint

`GET /api/v1/health/` runs a database connectivity query and returns a 503 response if the database is unavailable. It is a basic application/database health check. It does **not** validate S3, ClamAV, HesabPay, backup freshness, frontend delivery, or end-to-end checkout.

Use it for the platform's HTTP health check, not as the sole readiness or launch gate.

### Launch readiness command

Run from `Backend/`:

```bash
python manage.py check_launch_readiness
```

The command checks PostgreSQL connectivity/vendor, private S3 configuration and a temporary object write/read/delete round trip, ClamAV daemon ping and detection of a temporary EICAR test signature, and HesabPay sandbox configuration. The EICAR sample is created in a temporary file and removed automatically; it is not uploaded as a user asset. A failure exits non-zero. It does not execute a payment, verify provider onboarding or virus-definition freshness, validate the bucket's public-access policy, or perform a backup/restore drill. It is intentionally non-destructive to orders and ledger records.

### Read-only operational audits

```bash
python manage.py audit_commerce_state --format json --limit 200
python manage.py audit_financial_ledger --format json --limit 500
```

These commands produce read-only diagnostic reports. Review unresolved payment attempts, successful payment attempts with unpaid orders, stale asset scans, unverified payment events, journal integrity errors, and approved refunds awaiting provider follow-up. Do not manually edit financial rows to clear an alert. Escalate discrepancies for an independently reviewed reconciliation procedure.

## 6. PostgreSQL backup procedure

Use managed PostgreSQL automated backups and point-in-time recovery where available. Set and document the recovery point objective (RPO), recovery time objective (RTO), retention, encryption, and backup ownership with the provider. The repository utilities below provide an additional encrypted logical backup; they do not replace provider-managed PITR, scheduling, retention, or off-host replication.

Use a trusted Linux operator host with PostgreSQL client tools, age, GNU coreutils, and a protected libpq password file. Use separate least-privilege backup and restore roles. The scripts enforce a mode-0600 PGPASSFILE, mode-0700 backup directory, and stream the custom-format dump through age so no plaintext archive is written to disk.

**Verify PostgreSQL TLS, not merely encryption.** Require TLS at the managed database provider and use libpq certificate and hostname verification for operator connections. Obtain the provider's trusted CA certificate through its authenticated control plane, store it as a protected operator-managed file, and set `PGSSLMODE=verify-full` plus `PGSSLROOTCERT=/path/to/provider-ca.pem` for both backup and restore commands. Confirm the certificate hostname matches `PGHOST`; do not downgrade to `require`, `prefer`, or `disable` to work around certificate errors. For Django, configure the provider-supported PostgreSQL SSL mode and CA through the server-side `DATABASE_URL`/database options, then verify the effective connection policy without printing credentials. If the provider uses a documented system trust store, follow its supported CA procedure rather than inventing a certificate path.

```bash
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
```

The backup script encrypts the custom-format dump as a stream and publishes the encrypted artifact with a SHA-256 sidecar only after the encryption pipeline succeeds. Store the backup mount encrypted at rest, restrict and audit access, and replicate approved artifacts off-host. The script does not configure provider backups, retention, remote replication, or PITR.

Record UTC timestamp, artifact identifier, source database identifier and PostgreSQL version, encrypted artifact size/checksum, retention expiry, operator, and off-host replication reference. Never record connection strings, passwords, age identities, access keys, or secret values in evidence.

## 7. Isolated restore drill

Restore only into a fresh, disposable, isolated non-production PostgreSQL instance. Use a restore-only role with no production privileges. The script requires an exact host allow-list, an explicit RESTORE_ENVIRONMENT=non-production marker, a new database name with a trevyqo_restore_ or qa_restore_ prefix, and refuses existing targets. It verifies the checksum and encrypted archive before database mutation and streams decryption directly into pg_restore.

```bash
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
export PGDATABASE="trevyqo_restore_20261205"

chmod 600 "$PGPASSFILE" "$AGE_IDENTITY"
bash scripts/qa/restore_postgres_isolated.sh
```

After restore, run Django checks, migration consistency checks, and read-only commerce/ledger audits against the isolated database. Compare expected row counts and referential integrity for users, listings, orders, payment attempts/events, refunds, audit records, and ledger journals. Do not invoke external payment, email, webhook, payout, or other side effects during the drill.

Record the exact backup identifier and timestamp, PostgreSQL source/target versions, restore start/end UTC times and duration, target instance identifier, observed RPO/RTO against owner-approved objectives, row counts, audit outcomes, discrepancies, operator, and evidence URI. Delete the isolated target only after evidence is retained and the owner approves cleanup.

The Python operations-script tests use isolated stub executables. They verify guardrails and streaming behavior; they are not a live PostgreSQL backup, real age interoperability test, or restore drill. A restore drill is accepted only when the real database restore and data/application integrity checks pass and measured RPO/RTO meet approved objectives.

## 8. Release, rollback, and incident handling

### Release sequence

1. Capture the current deployment revision and confirm a recent recoverable database backup.
2. Deploy the reviewed backend revision.
3. Apply the reviewed database migration plan once.
4. Deploy the frontend built against the matching API contract.
5. Verify HTTP health, static frontend delivery, logs, and non-financial smoke paths.
6. Run the non-destructive readiness and read-only audit commands.
7. Confirm sandbox-only payment configuration and the disabled live-payment gate.
8. Observe error rates, database connections, scanner queue age, storage failures, and webhook verification failures.

### Rollback

- Roll back application code to the last known-good immutable deployment revision when a release causes errors.
- Do not assume a database migration is safely reversible. Inspect migration operations and use a forward fix or a verified restore plan when schema/data changes prevent code rollback.
- Never restore a production database solely to hide an application defect; obtain incident-owner approval and account for data loss against the RPO.
- Preserve payment/provider events and audit evidence. Do not delete, rewrite, or manually mark transactions as paid during rollback.

### Security or payment incident

- Disable new checkout through the approved operational control if payment verification is uncertain; do not enable live mode.
- Preserve logs and provider references with secrets and personal data redacted.
- Reconcile provider evidence against payment attempts, immutable events, orders, and ledger journals.
- Escalate discrepancies to the designated security and accounting reviewers.
- Do not issue refunds, payouts, transfers, or manual ledger corrections from this runbook.

## 9. Required operational evidence before launch

The service owner must retain:

- Exact release commit and successful CI run.
- Hosting topology and non-secret environment checklist.
- PostgreSQL backup policy, retention, RPO/RTO, and successful isolated restore report.
- S3 bucket policy review, encryption/versioning configuration, and application round-trip result.
- ClamAV engine/definition timestamp and isolated clean/EICAR/digest/timeout test evidence.
- HesabPay sandbox merchant onboarding and provider-approved end-to-end test references.
- Payment/order/ledger reconciliation report and accounting approval.
- Independent security review, incident-response contacts, and remediation evidence.
- Named operational approver and an explicit go/no-go decision.

## 10. Current known limitations

- `GET /api/v1/health/live/` is a dependency-free liveness probe: it confirms the Django process can serve a request and deliberately does not query PostgreSQL.
- `GET /api/v1/health/` is the database readiness probe: it executes `SELECT 1` and returns HTTP 503 when PostgreSQL is unavailable. It does not validate S3, ClamAV, or HesabPay.
- The launch readiness command does not test backup/restore, provider transaction behavior, virus-definition freshness, or independent policy review. Its EICAR probe verifies scanner detection only; run separate isolated asset-flow tests for quarantine, digest mismatch, and delivery blocking.
- External infrastructure (managed PostgreSQL backup/PITR, private S3 policy, ClamAV worker, and HesabPay merchant onboarding) must be provisioned and verified outside GitHub CI.
- Green CI proves only the checks defined in the workflow; it is not a deployment, financial, legal, accounting, or security certification.

Keep these limitations visible until supported by recorded operational evidence.
