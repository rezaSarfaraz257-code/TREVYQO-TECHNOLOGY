# Initial Architecture

## Architectural approach

Start with a **modular monolith**. It keeps deployment, hosting, and operational costs low while preserving clear domain boundaries. Do not introduce microservices, event streaming infrastructure, Kubernetes, or a custom blockchain before measurable scale requires them.

## Logical modules

- Identity: users, profiles, roles, authentication.
- Marketplace: categories, listings, publication workflow.
- Commerce: order creation, order snapshots, state transitions.
- Payments: provider-neutral payment intents, verified webhook ingestion, reconciliation.
- Delivery: protected digital deliverables and service milestones.
- Moderation: reports, reviews, administrative decisions.
- Audit: append-only records of security-sensitive and privileged actions.

Modules may live in separate Django apps while sharing one PostgreSQL database and one deployment unit initially.

## System boundaries

- React client communicates with the backend through a versioned JSON API.
- Django REST Framework owns business rules and authorization.
- PostgreSQL is the source of truth for users, listings, orders, payment records, and audit events.
- Object storage is accessed through a private-storage abstraction; signed URLs, if used, must be short-lived and authorized.
- Payment providers are external systems. A provider adapter isolates provider-specific APIs and webhook formats.
- Email and background jobs are adapters, not assumptions embedded in domain logic.

## Core consistency rules

1. A client request never marks an order paid.
2. Payment webhooks are authenticated, signature-verified, replay-protected, and idempotent.
3. Order/payment transitions run transactionally and reject invalid transitions.
4. Provider events are persisted before being acknowledged where practical; reconciliation handles missed or delayed events.
5. Money is stored as integer minor units plus currency; no binary floating-point calculations.
6. Privileged operations are authorized server-side and audited.
7. Unpublished listings and private deliverables are inaccessible to anonymous users.

## API conventions

- Prefix API routes with `/api/v1/`.
- Use serializers for input validation and explicit response schemas.
- Use consistent pagination and structured error responses.
- Publish an OpenAPI schema and keep it in CI validation.
- Avoid exposing internal exception details to clients.

## Deployment shape

Initial deployment may use one backend service, one frontend static build, and one managed PostgreSQL database. Keep configuration environment-driven. Add a worker only when asynchronous tasks are introduced. Use HTTPS at the edge, health checks, structured logs, database backups, and documented restore drills.

## Future TVQ boundary

TVQ is not part of the MVP domain model. Any future token-related work requires a separate architecture decision covering legal classification, jurisdiction, utility, custody model, threat model, key management, independent audit, and operational funding. The marketplace must remain fully usable without TVQ.
