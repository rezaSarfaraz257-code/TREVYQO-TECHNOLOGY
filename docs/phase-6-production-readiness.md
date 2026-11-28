# Phase 6 — Production Readiness & Transaction Reliability

## Scope and safety boundary

Phase 6 hardens the commerce platform for controlled production preparation. It does not enable live payments, issue refunds, transfer seller funds, or change any order/payment status through an operator command. The verified HesabPay webhook remains the only automated source that can mark an order paid.

## Private durable object storage

The `PrivateAssetStorage` adapter supports:
- `filesystem` for local development only.
- `s3` for production S3-compatible private buckets, including AWS S3 and compatible providers.

Production (`DJANGO_DEBUG=False`) now requires `PRIVATE_ASSET_STORAGE_BACKEND=s3` and a non-empty `PRIVATE_ASSET_STORAGE_BUCKET`. The storage adapter disables public ACLs, uses server-side AES-256 encryption, disables key overwrite, and does not expose a public URL or a local filesystem path for object storage. Downloads continue to stream through the authenticated API after order and scan-state checks.

Required production environment variables:
- `DJANGO_DEBUG=False`
- `PRIVATE_ASSET_STORAGE_BACKEND=s3`
- `PRIVATE_ASSET_STORAGE_BUCKET` — private bucket name.
- `PRIVATE_ASSET_STORAGE_REGION` — bucket region.
- `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` — injected by the deployment secret manager; never commit them.
- `PRIVATE_ASSET_STORAGE_ENDPOINT_URL` — optional S3-compatible endpoint.
- `PRIVATE_ASSET_STORAGE_PATH_STYLE=true` — only for providers requiring path-style addressing.

The bucket itself must have public access blocked, versioning enabled where available, lifecycle/backup policies, TLS-only access, and a least-privilege application identity restricted to the configured bucket/prefix. Application-level private storage is not a substitute for provider-side bucket policy.

## Malware scanning with object storage

The scanner no longer depends on `FieldFile.path`. It streams the object into a private temporary file, recomputes SHA-256, and only invokes ClamAV when the bytes match the immutable upload digest. A digest mismatch is rejected and deactivated. Scanner, storage, or timeout errors leave the asset quarantined (`pending_scan`); no error path makes an asset downloadable.

Run a separate worker/scheduled process:

```bash
python manage.py scan_digital_assets --limit 100
```

Set `CLAMDSCAN_BINARY` and `CLAMAV_SCAN_TIMEOUT_SECONDS` for the runtime. The worker image must contain a maintained ClamAV engine and updated virus definitions. Do not run the scanner in the web request process. Use a scheduler or dedicated worker with bounded concurrency and alert on old pending/scanning assets.

## Payment and asset operations audit

A read-only management command exposes unresolved payments and stale asset scans:

```bash
python manage.py audit_commerce_state
python manage.py audit_commerce_state --format json --limit 200
```

The report includes initializing/unknown/review-required attempts, expired pending sessions, successful attempts whose order is not paid/fulfilled, stale asset scans, and unverified payment-event counts. It never changes payment or asset state.

The official HesabPay transaction-detail endpoint is implemented as a **read-only** lookup: `GET /api/v1/hesab/get/transaction-detail/{transaction_id}`, authenticated with the server-side API key. The transaction ID is URL-encoded and the returned transaction ID must exactly match the requested ID.

Run the operator lookup:

```bash
python manage.py reconcile_hesabpay_attempts --format json --limit 25
```

Configure `HESABPAY_MERCHANT_ACCOUNT_NUMBER` to compare the receiving account. The report compares the received amount with the order snapshot as a diagnostic only. HesabPay documents that the received amount can differ because of fees or separate transfers; therefore an amount mismatch is not automatically a failed payment, and an exact match is only a candidate for manual confirmation. Provider `success: true` means a transaction record was found, not that payment succeeded. The command never interprets provider status codes as paid, never updates payment/order state, and never triggers fulfillment. Verified webhooks remain the automated payment-confirmation path. Ambiguous transfers remain in manual review; no new checkout attempt is created until the existing attempt is resolved.

## CI behavior

The Quality workflow now runs for pull requests targeting both `main` and `feat/**`. This is required because the project uses dependency-chained feature PRs rather than targeting `main` immediately. Push validation remains enabled for `main`, `feat/**`, and `fix/**`.

## Production launch gates

- Verify S3 bucket policy, credentials, encryption, restore, and lifecycle behavior in a non-production bucket.
- Deploy ClamAV worker with updated definitions and prove clean, infected, tampered, missing-object, and timeout cases fail safely.
- Configure scheduled read-only audit reporting and alert thresholds.
- Confirm HesabPay merchant account, webhook registration, transaction reconciliation API, and sandbox end-to-end behavior.
- Perform backup/restore, database migration, access-control, rate-limit, and incident-response drills.
- Keep live payments, refunds, payouts, and any financial state repair behind a separately reviewed, explicitly authorized release gate.

## Validation added in this phase

- S3 storage configuration tests verify private ACL behavior, server-side encryption, short-lived authenticated storage configuration, and no exposed storage URL/path.
- Scanner test verifies SHA-256 mismatch prevents ClamAV invocation and rejects the asset.
- Operations command tests verify JSON reporting and prove unresolved payment states remain unchanged.
- Existing Django checks, migration drift, backend tests, TypeScript, ESLint, and production build remain required CI gates.

A green CI run is necessary but not sufficient for production launch. This phase is a code and operational-readiness increment, not proof of a deployed S3 bucket, a live ClamAV worker, or a successful real-money transaction.
