# TREVYQO QA Test Strategy

Owner: Agent 4 — QA / DevOps / SRE / Product Security  
Status: Baseline strategy. Execution evidence belongs in RELEASE_ACCEPTANCE.md.

## Release risk model

| Priority | Risk | Examples | Minimum evidence |
|---|---|---|---|
| P0 | Financial loss, unauthorized access, cross-tenant disclosure, data loss | Forged payment, ledger mutation, tenant IDOR, unauthorized download | Positive and negative tests, PostgreSQL, sandbox where available, independent review |
| P1 | Purchase/delivery failure, unrecoverable data, privilege escalation | Checkout, refund, malware scanning, restore | API + browser, isolated recovery drill, audit trail |
| P2 | Usability, accessibility, performance | Keyboard journeys, mobile layout, slow queries | Playwright, axe, Lighthouse/trace, query analysis |
| P3 | Cosmetic defects | Styling/copy | Regression/manual review |

No unresolved P0/P1 financial-integrity, tenant-isolation, security, or recovery finding may be silently waived. CI green alone never means GO.

## Coverage matrix

| Domain | Critical cases | Assertions |
|---|---|---|
| Authentication | Register, duplicate identity, login, bad password, refresh rotation, logout, throttling | Revoked tokens fail; no token leakage; safe errors |
| Organization isolation | Separate tenants, guessed IDs, active-org switch | All reads/writes scoped; cross-tenant requests denied without data disclosure |
| Membership / permissions | Owner/admin/member/removed user/last owner | Server-side authorization on every mutation; role changes take effect |
| Marketplace | Anonymous/auth browse, filters, pagination, unpublished listing | Only published/approved listings visible; invalid filters rejected |
| Product publishing | Seller create/edit/publish, invalid metadata, wrong owner | Ownership and state transitions enforced |
| Checkout | Missing/repeated idempotency key, changed listing, own purchase | One durable order; immutable price/currency/title; conflicting key reuse rejected |
| Payment verification | Invalid signature, wrong amount/currency, unknown attempt, replay, timeout | Redirect never marks paid; verified correlated event only; exactly-once processing |
| Order lifecycle | Awaiting, paid, fulfilled, cancelled, failed, duplicate event | Legal transitions only; buyer/seller visibility; purchase facts immutable |
| Digital delivery | Paid buyer, unpaid buyer, unrelated user, expired link, malicious upload | Private object; authorization before signed URL; scan before release |
| Refunds | Unauthorized/duplicate request, provider timeout, confirmed reversal | Review != execution != confirmed refund; exactly-once ledger reversal |
| Financial ledger | Balanced posting, duplicate event, mutation attempt, reconciliation drift | Exact currency precision, balanced, append-only, idempotent, alert on drift |
| Subscription entitlements | Active/expired/cancelled/missing/wrong organization | Server-authoritative entitlement and expiry |
| API failures | 400/401/403/404/409/429/5xx, malformed provider payload | Stable errors, no secrets/tracebacks, safe retries and rate limits |
| Recovery | Encrypted backup, corruption, isolated restore, migrations | Integrity, app-readable restore, ledger invariants, measured RPO/RTO |

## Test layers and isolation

1. Unit/domain: validators, state machines, signatures, idempotency, ledger math, permission predicates.
2. API/integration: Django APIClient; PostgreSQL 16 CI service for constraints, locking, migrations, transactions.
3. Browser: Playwright against a disposable PostgreSQL 16 environment and unique users. The current suite exercises registration/login, marketplace detail, checkout safe-failure, order state, refund request against a synthetic balanced ledger, authorized download and cross-user denial, seller order management/draft moderation, organization/workspace creation, tenant IDOR, API security headers/CORS, axe, mobile overflow, and browser/API timing evidence. Never production data.
4. Security: dependency and secret scans, tenant IDOR, CSRF/CORS, upload validation, throttling, sensitive output, headers, container scan where Docker targets exist. Browser E2E includes a real-origin CORS preflight probe for the custom `Idempotency-Key` header, isolating browser policy failures from checkout UI behavior.
5. Performance/accessibility: production bundle size, Lighthouse mobile/desktop, LCP/INP/CLS, API p50/p95, query count/plans, axe WCAG 2.2 AA and manual keyboard.
6. Operations: backup/restore drill, health/readiness, deployment smoke, rollback/runbook.

Every browser run creates unique buyer, seller, owner, admin, member and unrelated-tenant identities. Tests are order-independent, use separate browser contexts, clean up fixtures, and redact tokens/cookies/payment identifiers from artifacts. Destructive tests require an explicit disposable-environment guard.

Payment tests use sandbox credentials only. Without credentials, test adapter contracts, invalid signatures, replay, malformed payloads, timeouts and safe pending/failed states. A simulated adapter test is never described as a real sandbox payment.

## Security checklist

- [ ] Python/npm vulnerability audits; preserve report; fail on critical/high.
- [ ] Current-tree and git-history secret scan; investigate all findings.
- [ ] AuthN/AuthZ, tenant IDOR, role escalation and object-level permissions.
- [ ] CSRF on cookie-authenticated unsafe requests; strict CORS allowlist.
- [ ] Input validation, mass assignment, path traversal, SSRF, unsafe URLs.
- [ ] Upload MIME/content mismatch, size limits, archive bombs, scanner fail-closed.
- [ ] Anonymous/user/payment rate limits and retry amplification.
- [ ] Sensitive response/log exposure; TLS, HSTS and security headers.
- [ ] Container scan for actual build targets; no silent suppression.
- [ ] Webhook authenticity, replay/idempotency, amount/currency/merchant correlation.

## Performance and accessibility

Record exact SHA, environment, browser, device/network profile, sample size, p50/p95 and raw artifacts. Establish performance budgets from a measured baseline, not retroactively. Manually verify keyboard-only login, marketplace, purchase initiation, refund request, organization switch and membership management: visible focus, logical order, dialog focus trap/return, labels, error announcements, zoom/reflow and reduced motion.

CI must report SHA, runtime versions, command, duration and artifact links. Skips require explicit reasons and never count as passes. Upload Playwright traces/screenshots/reports on failure with secret redaction.

## Existing evidence boundary

Backend tests already cover order snapshot immutability, idempotent checkout, buyer/seller order visibility and rejection of client-side payment-state tampering. Quality CI includes Django tests/checks, migration checks, PostgreSQL integration and frontend typecheck/lint/build. These do not prove complete browser journeys, real provider transactions, production object storage/scanning or production recovery.


## Coverage truth table and known automation gaps (2026-12-05)

The coverage matrix above is the **target strategy**, not a claim that every listed case is already automated. The currently committed Playwright suite has the following concrete test cases:

- Public marketplace listing/detail rendering.
- Real-origin browser CORS preflight and POST reachability probe for `Idempotency-Key` on orders, payment and refund routes.
- Checkout safe-failure when HesabPay credentials are absent; order remains awaiting payment.
- One seeded paid-order refund submission plus authorized download and unrelated-user download denial (Chromium only because it mutates a shared seeded fixture).
- Seller received-order view, product draft creation/review submission and executable-extension upload rejection.
- Organization/workspace creation and switching plus unrelated-tenant membership denial.
- Payment-success query tampering does not upgrade an unpaid server-side order.
- Public-page serious/critical axe scan, mobile horizontal-overflow check, API security-header/CORS-origin check, and diagnostic browser/API timing baseline.

The following target-strategy cases are **not yet proven by the current browser suite** and must not be described as passing based only on these tests: session expiry/refresh recovery; invalid credentials and duplicate registration UX; payment-provider initiation/verified webhook/failed or pending provider lifecycle; repeated order-submit concurrency and key-reuse conflict; refund authorization/duplicate/reversal/ledger reconciliation; explicit admin/member role matrix and last-owner protection; full cross-tenant read/write coverage beyond the tested membership endpoint; signed-link expiry and private R2/S3 object controls; malware scanner fail-closed/EICAR; keyboard-only full journeys; mobile-specific authenticated checkout/refund; and production staging/rollback.

The current refund/download test is intentionally skipped in the mobile Chromium project because it mutates a shared seeded paid-order fixture. That skip means mobile refund/download is **not covered**, not passed. The CORS probe and other non-mutating cases still run in both configured browser projects.

Fixture isolation is partial: the suite creates unique identities for registration/tenant tests, but uses fixed seeded seller and buyer accounts and shared seeded marketplace/order fixtures for other journeys. It is therefore not accurate to claim that every journey uses unique identities or fully isolated per-test fixtures. CI uses a fresh disposable PostgreSQL service per workflow run; within that run, seeded records are shared where documented.

### Dependency determinism gap

At this checkpoint, neither `Frontend/package-lock.json` nor `e2e/package-lock.json` is committed. Workflows still use `npm install`, so transitive dependency resolution is not reproducible from a committed lockfile. The security workflow's generated package lock is ephemeral and is not a substitute for a reviewed committed lockfile. Do not claim `npm ci` compliance until maintainers generate, review and commit both lockfiles and CI switches to `npm ci`.

### Current observed blockers

- Issue #38 remains OPEN/P1. Main's `Backend/config/settings.py` configures allowed origins but does not extend `CORS_ALLOW_HEADERS` with `idempotency-key`; the browser regression assertion remains a required fail-closed gate.
- Refund GET returning `404 {"detail":"No refund request exists."}` is the current no-request state and frontend maps it to null. It is not by itself proof of a missing route. The POST transition still requires browser verification after CORS is corrected.
- Automated static scans are not a penetration test. QA script restore tests are not production restore evidence.
