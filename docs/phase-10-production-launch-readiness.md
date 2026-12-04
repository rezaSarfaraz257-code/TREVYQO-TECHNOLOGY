# Phase 10 — Production Launch Readiness

## Release boundary

Phase 10 prepares the marketplace for controlled deployment and sandbox acceptance. It does **not** authorize live payment capture, real refunds, seller payouts, wallet transfers, or custody. The default `HESABPAY_LIVE_PAYMENTS_ENABLED` value is false. Production-mode checkout and non-validation payment webhooks fail closed until a separate, explicitly approved launch gate is enabled.

## Implemented in this phase

- `check_launch_readiness` performs non-destructive checks for a PostgreSQL connection, private S3 configuration and an object write/read/delete round trip, ClamAV daemon ping plus temporary local EICAR test-signature detection, and HesabPay sandbox/refund configuration. The EICAR fixture is created in a temporary local file, never uploaded to object storage, and removed after the scanner invocation.
- Temporary S3 probes use random object names and are deleted after the check. A cleanup failure is surfaced as a warning.
- The readiness command never creates a payment, changes an order, or modifies financial ledger state.
- Live HesabPay checkout and financial webhook processing are guarded by `HESABPAY_LIVE_PAYMENTS_ENABLED`, default false.

Run from `Backend/`:

```bash
python manage.py check_launch_readiness
python manage.py audit_commerce_state --format json
python manage.py audit_financial_ledger --format json
python manage.py scan_digital_assets --limit 100
```

A failed readiness check exits non-zero. A passing command only proves the checks that it actually performs; it does not certify provider onboarding, backup recovery, legal compliance, or security approval.

## Deployment requirements

### Private S3-compatible storage

- Use a dedicated private bucket; block all public access and public ACLs.
- Require TLS and server-side encryption; use a least-privilege runtime identity restricted to the asset bucket/prefix.
- Enable versioning where supported and define retention/lifecycle policies.
- Confirm bucket-region, endpoint, IAM permissions, encryption, object-lock/retention requirements, and recovery procedures.
- Never place cloud credentials in source control, frontend variables, logs, or support tickets.

### ClamAV worker

Run the existing worker as a separate process/container, not inside web request workers:

```bash
freshclam
python manage.py scan_digital_assets --limit 100
```

Schedule repeated bounded batches with a single-flight/overlap policy appropriate to the deployment. Monitor daemon health, definition-update age, queue age, scan errors, rejected files, and quarantined assets. The readiness command pings clamd and invokes clamdscan against a temporary local EICAR test-signature fixture; this checks signature detection by the configured scanner path but does not prove definitions are current, worker scheduling is healthy, uploaded-object quarantine works, or delivery remains blocked on all failure paths. Before launch, run controlled clean, EICAR test-signature, tampered-digest, missing-object, and timeout tests in an isolated environment.

### HesabPay sandbox

- Complete merchant/developer onboarding and obtain the actual merchant API key and account number directly from HesabPay.
- Configure only server-side secrets: `HESABPAY_ENVIRONMENT=sandbox`, `HESABPAY_API_KEY`, and `HESABPAY_MERCHANT_ACCOUNT_NUMBER`.
- Register the sandbox webhook endpoint and complete provider-approved test checkout, signature verification, success/failure webhook, replay, timeout, and reconciliation scenarios.
- Verify the receiving merchant account and exact transaction references. Do not treat browser redirects as payment confirmation.
- Do not switch to production API hosts or enable `HESABPAY_LIVE_PAYMENTS_ENABLED` during Phase 10.

The readiness command checks configuration only; it deliberately does not invent or call an undocumented provider health endpoint.

### PostgreSQL backup and recovery

- Use managed PostgreSQL with automated encrypted backups and point-in-time recovery where available.
- Define RPO/RTO and retention with the hosting provider.
- Perform a restore into an isolated database; verify migrations, user/order/payment/ledger row counts, referential integrity, and application startup.
- Record the restore timestamp, duration, operator, source backup identifier, and validation outcome. A successful backup job without a restore drill is not acceptance.

### Security and accounting acceptance

- Review authentication, staff/seller permissions, secrets, dependency/container vulnerabilities, rate limits, webhook replay protection, private object access, logs, and incident response.
- Reconcile sample sandbox transactions from provider evidence through payment attempts, immutable events, ledger journals, platform fee, and seller payable balances.
- Verify debit/credit equality, idempotency under retries, refund request authorization, and read-only audit behavior.
- Obtain independent security review and accounting sign-off before any real-money release.

## Required operator evidence

Keep a release evidence record containing: deployment revision, environment configuration checklist (never secret values), S3 policy and round-trip result, ClamAV version/definition timestamp and EICAR test result, sandbox transaction references, webhook delivery logs with secrets redacted, PostgreSQL restore report, security findings/remediation, ledger reconciliation, named approvers, and final go/no-go decision.

## Explicitly out of scope

Live payment capture, real refunds, seller payouts/transfers, custody, token issuance, and production financial activation. These require a separate release decision and provider/legal/accounting approval.
