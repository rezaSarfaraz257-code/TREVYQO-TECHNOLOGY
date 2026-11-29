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

- `PRIVATE_ASSET_STORAGE_BACKEND=s3`
- `PRIVATE_ASSET_STORAGE_BUCKET` set to a dedicated private bucket.
- `PRIVATE_ASSET_STORAGE_REGION` for AWS S3, or an HTTPS `PRIVATE_ASSET_STORAGE_ENDPOINT_URL` for a compatible provider.
- `PRIVATE_ASSET_STORAGE_PATH_STYLE=true` only when the selected provider requires it.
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

Refund requests and staff approvals are not provider refunds. The current application does not execute HesabPay refunds or reverse the ledger. Keep execution disabled until the provider contract, PIN encryption/secret handling, reconciliation, duplicate-execution prevention, and confirmed-success ledger reversal controls are implemented and reviewed. See [HesabPay Refund Safety and Operations](HESABPAY_REFUND_SAFETY.md) for the exact provider contract and required state machine.

## 4. Pre-deployment checklist

Before every release:

1. Confirm the intended commit SHA and that the PR is reviewed and merged into the deployment branch.
2. Confirm the Quality workflow has completed successfully for that exact commit.
3. Review dependency and security alerts; do not suppress a failing check merely to unblock deployment.
4. Verify the deployment environment has the required variables without printing secret values.
5. Verify production uses `DJANGO_DEBUG=false`, exact `DJANGO_ALLOWED_HOSTS`, HTTPS, PostgreSQL, and private S3.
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

Use managed PostgreSQL automated backups and point-in-time recovery where available. Set and document the recovery point objective (RPO), recovery time objective (RTO), retention, encryption, and backup ownership with the provider.

For an additional operator-controlled logical backup, use a trusted machine with an approved PostgreSQL client and a protected `PGPASSFILE` (mode `0600`) or provider-issued short-lived credential. Supply connection coordinates through libpq environment variables or a protected service definition. Do not put passwords or credential-bearing connection URIs in shell history, command arguments, CI logs, or process listings.

```bash
set -euo pipefail
umask 077

# Inject connection coordinates through a secret manager or protected shell.
# PGPASSFILE must be mode 0600; never print its contents.
export PGHOST="your-managed-postgres-host"
export PGPORT="5432"
export PGUSER="backup_operator"
export PGDATABASE="trevyqo"
export PGPASSFILE="/secure-secrets/trevyqo.pgpass"
chmod 600 "$PGPASSFILE"

# Use encrypted storage with restricted access.
BACKUP_DIR="/secure-backups"
mkdir -p "$BACKUP_DIR"
BACKUP_FILE="$BACKUP_DIR/trevyqo-$(date -u +%Y%m%dT%H%M%SZ).dump"
TEMP_BACKUP="$BACKUP_FILE.partial"
trap 'rm -f "$TEMP_BACKUP" "$TEMP_BACKUP.sha256"' EXIT

pg_dump --no-password --format=custom --no-owner --no-acl \
  --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
  --dbname="$PGDATABASE" --file="$TEMP_BACKUP"
test -s "$TEMP_BACKUP"
pg_restore --list "$TEMP_BACKUP" >/dev/null
sha256sum "$TEMP_BACKUP" > "$TEMP_BACKUP.sha256"

# Publish only after dump and archive validation both succeed.
mv "$TEMP_BACKUP" "$BACKUP_FILE"
mv "$TEMP_BACKUP.sha256" "$BACKUP_FILE.sha256"
trap - EXIT
```

After creation:

- Confirm the command exited successfully and the file is non-empty.
- Verify the checksum and store it separately from the backup.
- Confirm the backup is encrypted at rest and access is audited.
- Copy it to the approved off-site/independent backup location.
- Record UTC time, source database identifier, backup object identifier, size, checksum, retention expiry, and operator.
- Never treat a successful backup job as proof of recoverability; perform the restore drill below.

## 7. Isolated restore drill

Perform a restore into a new, isolated, non-production PostgreSQL database. Never restore over production as part of a drill.

```bash
set -euo pipefail

# Inject isolated restore connection values securely; never point these at production.
export PGHOST="isolated-restore-postgres-host"
export PGPORT="5432"
export PGUSER="restore_operator"
export PGPASSFILE="/secure-secrets/trevyqo-restore.pgpass"
chmod 600 "$PGPASSFILE"
export RESTORE_DATABASE_NAME="trevyqo_restore_drill"

# Provision an empty database on the isolated restore instance.
createdb --no-password --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
  "$RESTORE_DATABASE_NAME"

pg_restore --no-password --exit-on-error --no-owner --no-acl \
  --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
  --dbname="$RESTORE_DATABASE_NAME" "$BACKUP_FILE"

# The password remains in PGPASSFILE; libpq uses it for this URL.
# This URL points only to the isolated restore database.
export DATABASE_URL="postgresql://${PGUSER}@${PGHOST}:${PGPORT}/${RESTORE_DATABASE_NAME}"

# Run offline management checks only. DEBUG selects local non-S3 storage defaults;
# do not start a web server or use this environment for a deployed service.
export DJANGO_DEBUG="true"
cd Backend

python manage.py check
python manage.py migrate --check
python manage.py audit_commerce_state --format json --limit 1000
python manage.py audit_financial_ledger --format json --limit 5000
```

Do not run `check_launch_readiness` during a database-only restore drill unless every external integration is deliberately pointed at isolated test resources: its S3 probe writes and deletes a temporary object. If you run it in a separate infrastructure acceptance exercise, record missing S3, ClamAV, or HesabPay sandbox dependencies as limitations; do not add fake credentials or change the production gate to make the check appear green.

Validate the restored database independently:

- Django starts and migrations are consistent.
- Expected table and row counts are within the documented recovery window.
- Foreign-key integrity and critical user, listing, order, payment, event, refund, and ledger records are present.
- Ledger audit results are reviewed; investigate any integrity error.
- Sample non-sensitive application reads work against the restored database.
- No external payment, email, webhook, payout, or other side effect is triggered during the drill.

Record source backup ID, source timestamp, restore start/end UTC times, duration, database target, operator, validation results, row-count comparison, issues, and evidence location. Delete the isolated restore only after evidence is retained and the owner approves cleanup.

A restore drill is accepted only when the data and application checks pass and the measured RPO/RTO meet the targets approved by the service owner.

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
