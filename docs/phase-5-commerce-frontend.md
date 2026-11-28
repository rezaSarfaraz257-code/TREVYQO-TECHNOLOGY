# Phase 5 — Frontend Commerce Experience

## Scope

This phase connects the existing marketplace, identity, order, payment-attempt, and private-asset APIs to customer-facing and seller-facing workflows. It is a chained change based on Phase 4 and must be integrated only after its dependencies.

## Buyer workflows

1. Browse published listings and categories.
2. Open a listing detail view and inspect the server-provided title, summary, description, seller, category, price, and currency.
3. Register or sign in with email and password.
4. Create an order using a fresh `Idempotency-Key`; the backend remains authoritative for the item and price snapshot.
5. Start a HesabPay payment attempt using a separate idempotency key.
6. Redirect only to the validated hosted checkout URL returned by the backend.
7. Review orders and refresh their server-authoritative state.
8. Access digital assets only for paid/fulfilled digital-product orders; each file is streamed through the authenticated download endpoint.

## Payment-return invariant

The browser return query is treated only as a navigation hint. The UI never converts a query parameter, redirect, or client-side event into a paid order. A paid state is shown only when the orders API returns `paid` or `fulfilled` after the backend has processed a verified provider webhook.

## Seller workflows

- Edit the seller profile.
- Create draft digital-product or professional-service listings.
- Upload digital assets to the seller-owned private asset endpoint.
- Display the server-reported scan state.
- Submit eligible drafts for moderation.

The backend continues to enforce seller ownership, seller approval, listing state, category validity, file constraints, and malware-scan readiness. The frontend does not attempt to bypass these controls.

## API contracts used

- `POST /api/v1/auth/register/`
- `POST /api/v1/auth/token/`
- `POST /api/v1/auth/token/refresh/`
- `GET /api/v1/auth/me/`
- `GET /api/v1/categories/`
- `GET|POST /api/v1/listings/` (seller studio uses `?mine=true` to scope drafts and offers to the authenticated seller)
- `GET /api/v1/listings/{id}/`
- `POST /api/v1/listings/{id}/submit/`
- `GET|POST /api/v1/listings/{id}/assets/`
- `GET|POST /api/v1/orders/` (buyer history uses `?role=buyer`; the API also supports `role=seller` and `role=all`)
- `POST /api/v1/orders/{uuid}/payments/`
- `GET /api/v1/orders/{uuid}/assets/`
- `GET /api/v1/orders/{uuid}/assets/{asset_uuid}/download/`
- `GET|PATCH /api/v1/seller/profile/`

## Operational and security limitations

- JWTs are currently stored in browser localStorage because the backend exposes SimpleJWT bearer-token endpoints. This retains the existing API model; a future security review should evaluate an HttpOnly-cookie/BFF approach and a strict CSP.
- Payment success/failure return URLs must be configured to point to the deployed frontend. The UI treats return query parameters as untrusted and directs the buyer to refresh order state.
- A payment session is not proof of settlement. Merchant approval, live credentials, webhook registration, sandbox end-to-end verification, and reconciliation remain required.
- Private storage must be durable in production and the ClamAV scanner worker must be deployed. Upload UI availability alone does not make files downloadable.
- Seller payouts, refunds, disputes, automatic transaction reconciliation, service milestones, and seller order management are not included.

## Validation

The branch is subject to the repository Quality workflow: Django checks, migration drift check, backend tests, TypeScript typecheck, ESLint, and Vite production build. A Draft PR is not a production approval.
