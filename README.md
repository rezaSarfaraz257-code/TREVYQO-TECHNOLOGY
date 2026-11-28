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
- **Phase 2 — Commerce:** cart/checkout abstraction, orders, payment-provider adapter, delivery.
- **Phase 3 — Operations:** moderation, audit trail, observability, support workflows.
- **Phase 4 — Growth:** analytics, localization, seller tools, integrations.
- **Phase 5 — Commerce experience:** buyer checkout, order library, seller studio, and private digital delivery.
- **Phase 6 — Production readiness:** durable private object storage, fail-closed malware scanning, payment reconciliation visibility, operational audit commands, and release gates.
- **Phase 7 — Financial ledger:** append-only double-entry journals for verified payments, seller-payable accounting, platform fee configuration, seller-scoped ledger reporting, and read-only ledger audits. No automated payouts or refunds.
- **Phase 8 — Refund controls & reconciliation:** buyer-initiated full-refund requests, staff approval/rejection with immutable review history, and read-only reconciliation of HesabPay transactions against ledger snapshots. No refund execution or automatic reversals.
- **Future — TVQ feasibility:** legal assessment, utility specification, threat model, independent security review, and a separate go/no-go decision.

## Non-negotiable engineering rules

- No secrets in source control. Use environment variables and documented examples only.
- Validate authorization on the server for every protected operation.
- Use database constraints and transactions for money-adjacent state changes.
- Use idempotency for payment and order callbacks.
- Record immutable audit events for privileged and financial actions.
- Fail closed when payment verification or authorization is uncertain.
- Tests must exercise real application behavior; no fake success paths or placeholder security.
- Changes should be small, reviewable, tested, and documented.

## Status

The commerce implementation is being developed through dependency-ordered feature branches and draft pull requests. A phase is not considered production-ready merely because its code or CI checks pass; provider onboarding, deployment configuration, operational acceptance, and legal/accounting review remain separate gates.
