# TREVYQO TECHNOLOGY

**Build useful digital products. Connect creators and customers. Grow a sustainable technology ecosystem.**

TREVYQO is a product-first technology company. Its first software product is a digital-products and services marketplace. A future utility asset named **TVQ** may be considered only after the platform has real users, measurable utility, operational maturity, and legal review.

## Product principles

- Ship a useful, revenue-oriented product before introducing a token, exchange, custody, or custom blockchain.
- Treat TVQ as a future, optional ecosystem capability—not as a fundraising shortcut or a dependency of the MVP.
- Never imply that a payment, order, delivery, identity check, or blockchain transaction succeeded without authoritative confirmation.
- Keep payment providers, storage, email, and future blockchain integrations behind explicit interfaces.
- Minimize collection of personal data; never store raw card details, private keys, seed phrases, or payment credentials.
- Build for secure defaults, accessibility, responsive performance, observability, and maintainability.

## Initial product scope

The MVP will support:

1. Account registration, authentication, and profile management.
2. Browsable catalog of digital products and professional services.
3. Seller onboarding with controlled publishing.
4. Product/service detail pages and search/filtering.
5. Orders with explicit, auditable state transitions.
6. Delivery records for digital goods or service milestones.
7. Admin moderation and operational controls.
8. Payment-provider integration only after provider availability, legal feasibility, and settlement flows are verified for the target market.

The MVP will not implement a cryptocurrency, exchange, wallet custody, token sale, custom blockchain, or speculative trading.

## Technology baseline

- **Backend:** Python 3.12+, Django 5.2 LTS, Django REST Framework.
- **Frontend:** React, TypeScript, Vite.
- **Database:** PostgreSQL.
- **API contract:** OpenAPI schema generated from the backend.
- **Quality:** automated tests, linting, type-checking, dependency scanning, and CI.
- **Deployment:** container-ready services with environment-based configuration and health checks.

Exact dependency versions will be pinned and reviewed in project manifests as implementation begins. Prefer supported stable releases over experimental versions.

## Repository layout

```
Backend/       Django API and domain services
Frontend/      React + TypeScript application
docs/          architecture, decisions, security, product scope
.github/       CI workflows and contribution templates
```

## Development phases

- **Phase 0 — Foundation:** repository standards, architecture decisions, security baseline, CI.
- **Phase 1 — Core platform:** identity, catalog, seller profiles, product publishing.
- **Phase 2 — Commerce:** idempotent checkout and order lifecycle.
- **Phase 3 — Secure digital delivery:** private assets, malware quarantine, buyer-authorized downloads.
- **Phase 4 — HesabPay integration:** sandbox checkout, signed webhook verification, replay defense, and reconciliation boundaries.
- **Phase 5 — Commerce experience:** React storefront, buyer orders/library, seller studio, and accessible responsive workflows.
- **Phase 6 — Production readiness:** durable private object storage, fail-closed malware scanning, operational audit commands, and release gates.
- **Phase 7 — Financial ledger:** append-only double-entry journals for verified payments, seller-payable accounting, platform fee configuration, and seller-scoped reporting. No automated payouts or refunds.
- **Phase 8 — Refund controls & reconciliation:** buyer-initiated refund requests, staff review with immutable history, and read-only provider reconciliation. No refund execution or automatic reversals.
- **Phase 9 — Ledger integrity audit:** read-only validation of journal balance, account ownership, payment/order snapshots, provider references, and refund follow-up.
- **Phase 10 — Production launch readiness:** non-destructive infrastructure probes and a disabled-by-default live-payment release gate. Passing CI or readiness probes is not production launch approval.
- **Future — TVQ feasibility:** legal assessment, utility specification, threat model, independent security review, and a separate go/no-go decision.

## Production private asset storage

The production default is `PRIVATE_ASSET_STORAGE_BACKEND=disabled`: the API can start, but private digital-asset operations remain unavailable until a durable private bucket has passed deployed acceptance. Production explicitly rejects the ephemeral filesystem backend. Cloudflare R2 is supported through the S3-compatible adapter alongside AWS S3; support in code is not evidence that a bucket is provisioned or operational.

Only after a dedicated private bucket, least-privilege policy, and real deployed upload/read/delete plus unauthorized-access checks pass, configure these backend-only environment variables for Cloudflare R2:

- `PRIVATE_ASSET_STORAGE_BACKEND=s3`
- `PRIVATE_ASSET_STORAGE_BUCKET=<private R2 bucket name>`
- `PRIVATE_ASSET_STORAGE_REGION=auto`
- `PRIVATE_ASSET_STORAGE_ENDPOINT_URL=https://<Cloudflare account id>.r2.cloudflarestorage.com`
- `PRIVATE_ASSET_STORAGE_PATH_STYLE=false`
- `PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION=false`
- `AWS_ACCESS_KEY_ID=<R2 access key id>`
- `AWS_SECRET_ACCESS_KEY=<R2 secret access key>`

Create an R2 API token scoped only to the required bucket with object read/write permissions. Keep the bucket private; do not configure a public custom domain for buyer assets. Downloads are streamed through the authenticated Django endpoint only after buyer ownership, paid/fulfilled order state, active asset state, malware-scan readiness, and download-limit checks. The storage adapter does not expose public object URLs; bucket objects remain private. R2 manages encryption at rest automatically, so the AWS-specific `ServerSideEncryption: AES256` request parameter must be disabled for R2. The setting defaults to enabled for AWS S3 and can be explicitly disabled for compatible providers that manage encryption themselves.

Do not put credentials or connection strings in source control. Configure them only in the hosting provider's secret environment settings. Keep the backend on `disabled` until the acceptance evidence is recorded; never switch to `s3` based solely on the presence of environment variables. Object storage provisioning does not replace the separate ClamAV malware-scanning and acceptance requirements described in the production-readiness gates.

## Non-negotiable engineering rules

- No secrets in source control. Use environment variables and documented examples only.
- Validate authorization on the server for every protected operation.
- Use database constraints and transactions for money-adjacent state changes.
- Use idempotency for payment and order callbacks.
- Record immutable audit events for privileged and financial actions.
- Fail closed when payment verification or authorization is uncertain.
- Tests must exercise real application behavior; no fake success paths or placeholder security.
- Changes should be small, reviewable, tested, and documented.

## Current implementation status

Phases 0–10 have been integrated into `main`. The latest recorded Quality workflow validates Django checks, migration drift, backend tests, TypeScript, ESLint, and the Vite production build. The marketplace remains **pre-launch**: private S3 provisioning, ClamAV worker and EICAR acceptance, HesabPay sandbox merchant onboarding and end-to-end evidence, PostgreSQL restore drill, independent security review, and accounting approval are still external acceptance gates. Live payments remain disabled by default; no live capture, automated refunds, payouts, transfers, or custody are authorized by this codebase.
