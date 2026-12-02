# SaaS tenancy contract (Agent 1)

## Architecture and ownership

The platform remains a Django modular monolith. The `tenancy` app owns organizations, workspaces, memberships, plan definitions, subscription state, entitlement evaluation, and organization audit events.

Existing domain ownership remains unchanged:
- `api`: marketplace identity, seller profiles, categories, and listings.
- `commerce`: orders, payment attempts, refunds, ledger records, and digital delivery.
- `tenancy`: organization control plane only.

Do not create parallel organization, workspace, membership, or role tables in another agent's branch.

## API v1

All endpoints require JWT authentication.

### Organizations

- `GET /api/v1/organizations/`: paginated list of organizations where the authenticated user has a Membership.
- `POST /api/v1/organizations/`: create an organization. The authenticated caller is assigned the Owner role in the same database transaction and an `organization.created` audit event is appended.

Writable request fields: `name`, `slug`.
Read-only response fields: `id`, `role`, `created_at`.

### Workspaces

- `GET /api/v1/workspaces/`: paginated list of workspaces belonging to organizations where the caller has a Membership. Optional `organization=<id>` narrows this already-scoped queryset; it never grants access.
- `POST /api/v1/workspaces/`: create a workspace only when the caller is an Owner or Admin. Membership is re-read under a row lock inside the create transaction. The workspace and `workspace.created` audit event commit atomically.

Writable request fields: `organization`, `name`, `slug`.
Read-only response fields: `id`, `created_at`.

Cross-tenant organization identifiers are not treated as proof of access. Non-members receive a generic validation/not-found response; members without an administrative role receive HTTP 403.

- `GET /api/v1/workspaces/<workspace_id>/`: retrieve a workspace only for an organization member.
- `PATCH /api/v1/workspaces/<workspace_id>/`: Owners and Admins may update workspace name/slug; organization ownership is immutable and cannot be changed through this endpoint.
- `DELETE /api/v1/workspaces/<workspace_id>/`: Owners and Admins may delete a workspace.
- Workspace updates/deletions lock the organization and the actor's membership, re-check authority inside the transaction, and append an audit event atomically. Members retain read-only access; non-members receive 404.

#### Organization memberships

- `GET /api/v1/organizations/<organization_id>/memberships/`: list memberships only when the caller is already a member of that organization.
- `GET /api/v1/organizations/<organization_id>/memberships/<membership_id>/`: retrieve a membership within the caller's organization boundary.
- `PATCH /api/v1/organizations/<organization_id>/memberships/<membership_id>/`: owners may change a membership between Admin and Member. This endpoint cannot assign the Owner role.
- `DELETE /api/v1/organizations/<organization_id>/memberships/<membership_id>/`: owners may remove a membership.
- Membership mutations lock the organization row and re-check the actor's Owner role and target membership inside one transaction. This serializes concurrent role changes and prevents removing or demoting the last Owner.
- Successful role changes and removals append an immutable application-level audit event in the same transaction.
- Owner transfer is deliberately not exposed yet; it requires a dedicated transfer workflow with re-authentication and explicit acceptance.

### Plans and subscription visibility

The tenancy API contract is also maintained as OpenAPI 3.1 in `Backend/tenancy/openapi.yaml`.

- `GET /api/v1/plans/`: authenticated, read-only catalog of active plans. Prices are integer minor units and currency is explicit.
- `GET /api/v1/organizations/<organization_id>/subscription/`: Owner/Admin only. Returns plan code/name, lifecycle status, period end, and creation time. Provider customer/subscription identifiers are never serialized.
- `GET /api/v1/organizations/<organization_id>/subscription/events/`: Owner/Admin only, paginated lifecycle history. Provider metadata and idempotency keys are not exposed.
- `GET /api/v1/organizations/<organization_id>/audit-events/`: Owner/Admin only, paginated organization audit history. Members and non-members cannot enumerate privileged events.

Subscription lifecycle state is changed only through the internal `transition_subscription` domain service. It locks the organization and subscription rows, validates the state transition, requires a future billing-period end for Active/Trialing, applies optional active-plan changes, and appends an immutable SubscriptionEvent plus organization AuditEvent in one transaction. Idempotency keys are unique per organization and cannot be reused for a different event. Canceled and Expired subscriptions are terminal in this lifecycle model; reactivation requires a separately reviewed replacement-subscription workflow.

The supported states are Incomplete, Trialing, Active, Past due, Suspended, Canceled, and Expired. Only Active/Trialing with a future period end and an active plan can grant entitlements. Past-due grace periods, automatic renewal, proration, tax, invoice collection, payment-provider webhooks, and metered usage collection are not implemented. The `provider` event source is an internal trust boundary: integrations must verify provider signatures and event authenticity before calling the service. A lifecycle event is not evidence of a successful payment. No billing provider is connected and no payment success is fabricated.

Subscription event history is append-only at the application model/queryset layer and is not a tamper-proof external archive. Billing records are not represented until an authoritative provider integration and accounting contract exist.

## Pagination and errors

The API uses the project's existing DRF page-number pagination contract (default page size 12). Keep the global pagination behavior stable for existing marketplace endpoints. Validation errors use DRF's standard field-error response; authorization failures use standard 401/403/404 semantics.

## Authorization invariants

- Every organization/workspace read begins from the authenticated user's Membership relation.
- A caller-supplied organization ID is never proof of membership.
- Only owners and administrators may create workspaces.
- Workspace authorization is rechecked under a database row lock at write time to narrow role-change races.
- Organization creation and owner-membership creation are one database transaction.
- Audit events are append-only through the model API and read-only in Django Admin. This is application-level protection, not a tamper-proof external audit archive.
- No public endpoint exposes provider customer IDs or subscription internals.
- Plans are local entitlement definitions only. No billing provider is connected and no subscription may be marked paid based on a browser callback.
- Entitlements fail closed for missing, inactive, expired, or malformed subscription/plan metadata. Usage counts must be supplied by a trusted server-side metering source.

## Agent integration rules

1. Use `Organization`, `Workspace`, and `Membership` from `tenancy.models`; do not create parallel tenant or role tables.
2. For tenant-owned records, add a non-null Organization FK only with a data migration and a documented legacy-record ownership policy. Never infer tenant ownership from client input.
3. Querysets must filter by membership before object lookup; return 404 for cross-tenant object identifiers.
4. Permission checks must use Membership roles and run server-side. Never trust role, organization, owner, plan, or entitlement values submitted by the frontend.
5. Any mutation of organization-owned data should write an audit event in the same database transaction.
6. Any new tenant-aware service, background task, export, search index, cache key, object-storage key, or webhook must carry and enforce the organization boundary.
7. Subscription and Plan are metadata/entitlement foundations only. External billing, webhook verification, proration, tax, invitation delivery, and metered usage collection remain unimplemented.
8. Existing marketplace and commerce models are not yet tenant-scoped. Do not claim end-to-end tenant isolation until each affected model, service, background task, file key, and API endpoint is migrated and tested.

## Migration and rollout policy

- Deploy the additive tenancy migration before deploying code that references its tables.
- Existing marketplace rows remain in their current ownership model; no automatic organization assignment is performed.
- Backfill legacy records only after a product-approved ownership mapping exists and has been reviewed.
- Keep organization-scoped marketplace operations disabled until the backfill, query scoping, and cross-tenant regression tests ship together.
- Never rewrite or squash migrations already applied to a shared environment.
