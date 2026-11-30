# SaaS tenancy contract (Agent 1)

## Scope and data ownership

The `tenancy` Django app owns organizations, workspaces, memberships, plan definitions, subscription state, and organization audit events. It is the source of truth for organization membership and roles. The existing `api` app continues to own marketplace identity, seller profiles, categories, and listings. The `commerce` app continues to own orders, payment attempts, refunds, ledger records, and digital delivery.

## Authorization invariants

- Every organization/workspace read must begin from the authenticated user's Membership relation.
- A caller-supplied organization ID is never proof of membership.
- Only owners and administrators may create workspaces.
- Organization creation and owner-membership creation are one database transaction.
- Audit events are append-only through the model API and read-only in Django Admin.
- No public endpoint may expose provider customer IDs or subscription internals.
- Plans are local entitlement definitions only. No billing provider is connected and no subscription may be marked paid based on a browser callback.

## API v1

- `GET/POST /api/v1/organizations/`: list memberships or create an organization; creator becomes owner.
- `GET/POST /api/v1/workspaces/?organization=<id>`: list only workspaces belonging to organizations of which the caller is a member; create requires owner/admin role.

## Integration boundary for Agents 2–4

- Use `Organization`, `Workspace`, and `Membership` from `tenancy.models`; do not create parallel tenant or role tables.
- For tenant-owned records, add a non-null Organization FK only with a data migration and a documented legacy-record ownership policy. Never infer tenant ownership from client input.
- Querysets must filter by membership before object lookup; return 404 for cross-tenant object identifiers.
- Permission checks must use Membership roles and run server-side. Do not trust role, organization, owner, plan, or entitlement values submitted by the frontend.
- Subscription and Plan are metadata/entitlement foundations only. External billing, webhook verification, proration, tax, and payment state remain unimplemented.
- Existing marketplace and commerce models are not yet tenant-scoped. Do not claim end-to-end tenant isolation until each affected model, service, background task, file key, and API endpoint is migrated and tested.
