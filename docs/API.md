# Marketplace API — v1

Base path: `/api/v1/`

All responses are JSON. List endpoints use page-number pagination with 12 records per page.

## Public endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `health/` | Application and database health |
| GET | `categories/` | Active marketplace categories |
| GET | `listings/` | Published offers from approved sellers |
| GET | `listings/{id}/` | A published listing |

### Catalog query parameters

- `search`: searches listing title, summary, and description.
- `category`: filters by category ID.
- `page`: selects the page number.
- `ordering`: supported values are `created_at`, `price_minor_units`, and their descending forms.

Public catalog responses never include drafts, pending-review listings, rejected listings, archived listings, suspended sellers' listings, or listings in inactive categories.

## Identity endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `auth/register/` | Create account and an unapproved seller profile |
| POST | `auth/token/` | Obtain access and refresh JWTs using email and password |
| POST | `auth/token/refresh/` | Rotate a refresh token |
| GET | `auth/me/` | Retrieve the authenticated account |
| GET/PATCH | `seller/profile/` | Read or update the current seller profile |

Registration requires a valid email, a password of at least 12 characters that passes Django password validation, and a display name. Registration does not automatically approve a seller.

Send access tokens in the `Authorization: Bearer <access>` header. Access tokens expire after 10 minutes. Refresh tokens expire after one day and are rotated; the previous refresh token is blacklisted after rotation. Keep tokens out of URLs and logs.

## Seller listing endpoints

All seller listing operations require authentication and enforce ownership on the server.

| Method | Path | Purpose |
|---|---|---|
| POST | `listings/` | Create a draft listing |
| PATCH/PUT | `listings/{id}/` | Edit a draft or rejected listing |
| POST | `listings/{id}/submit/` | Submit a draft for moderation |
| POST | `listings/{id}/archive/` | Archive the seller's own listing |
| DELETE | `listings/{id}/` | Delete only a draft or rejected listing |

The client cannot set the seller, moderation status, moderation note, or publication timestamp. New listings always start in `draft`. Only an approved seller can submit a draft. An administrator must approve the listing before it appears in the public catalog.

## Listing payload

```json
{
  "title": "Professional interface kit",
  "summary": "A concise summary of the offer.",
  "description": "Full listing description.",
  "kind": "digital_product",
  "price_minor_units": 2500,
  "currency": "USD",
  "category": 1
}
```

`kind` accepts `digital_product` or `professional_service`. Price is a positive integer in the currency's minor unit; floating-point amounts are not accepted. The currency code must be three uppercase letters.

## Moderation

Seller approval and listing publication are separate decisions:

1. An administrator approves the seller profile in Django Admin.
2. The approved seller submits a draft.
3. An administrator reviews and approves or rejects the pending listing.
4. Only published listings from approved sellers and active categories are publicly visible.

This API does not process payments, hold funds, issue tokens, or interact with a blockchain.


## Commerce orders

Order creation and order visibility are documented in [COMMERCE.md](./COMMERCE.md).

- `POST /api/v1/orders/` requires an authenticated buyer, a published listing ID, and an `Idempotency-Key` header.
- `GET /api/v1/orders/` and `GET /api/v1/orders/{uuid}/` are scoped to the authenticated buyer or listing seller.
- `POST /api/v1/orders/{uuid}/cancel/` is available only to the buyer while the order is awaiting payment.
- Order responses explicitly represent unpaid order records. No payment endpoint exists in this phase.


## Private digital delivery

The complete security contract, ClamAV operation, and deployment limitations are documented in [SECURE_DELIVERY.md](./SECURE_DELIVERY.md).

- `POST /api/v1/listings/{listing_id}/assets/` uploads a private asset using multipart field `file`; seller ownership, listing state, file size, and extension are validated.
- `GET /api/v1/listings/{listing_id}/assets/` lists asset metadata for the listing owner only.
- `DELETE /api/v1/listings/{listing_id}/assets/` soft-removes an asset using `asset_id`, while the listing is draft or rejected.
- `GET /api/v1/orders/{order_id}/assets/` lists clean assets only for the authenticated buyer of a paid digital-product order.
- `GET /api/v1/orders/{order_id}/assets/{asset_id}/download/` streams the private file only to that paid buyer.

Uploads remain quarantined until the ClamAV management command marks them clean. No public media URL is exposed and no client-facing payment-completion endpoint is provided.


## HesabPay payment sessions and webhooks

See [HESABPAY_PAYMENTS.md](./HESABPAY_PAYMENTS.md) for the provider contract, environment configuration, webhook trust model, and production requirements.

- `POST /api/v1/orders/{uuid}/payments/` creates or resumes a hosted checkout session for the authenticated buyer. Requires an `Idempotency-Key` header.
- `GET /api/v1/orders/{uuid}/payments/` lists payment attempts for the authenticated buyer.
- `POST /api/v1/webhooks/hesabpay/` receives provider validation challenges and signed payment events.

Only AFN orders within the provider's published amount limit are accepted. Order state changes to `paid` only after the server verifies the HesabPay webhook signature and matches the merchant reference, amount, currency, and transaction reference. Browser redirects never confirm payment.


## Seller financial ledger

- `GET /api/v1/seller/ledger/` returns the authenticated seller's AFN payable balance, aggregate credits/debits, and up to 50 recent ledger entries.
- A user without a seller profile receives 404. The endpoint is read-only and does not initiate or request a payout.
- The displayed balance is an accounting payable only; it is not a confirmed bank balance or an immediately withdrawable amount.

The accounting model, fee configuration, operational audit, and payout exclusions are documented in [phase-7-financial-ledger.md](./phase-7-financial-ledger.md).


## Refund request and review

- `POST /api/v1/orders/{order_id}/refunds/` — authenticated order buyer may request a full refund with an `Idempotency-Key` header and a reason.
- `GET /api/v1/orders/{order_id}/refunds/` — buyer-only read of the existing request.
- `POST /api/v1/staff/refunds/{refund_id}/review/` — staff-only approval or rejection with an optional review note.
- A refund approval is only permission to proceed with manual provider processing. It does not execute a refund, change the order status, or reverse the ledger.
- Only one full-refund request is allowed per order. The amount is derived from the verified ledger journal, not client input.

The request lifecycle, reconciliation command, and production gates are documented in [phase-8-refunds-reconciliation.md](./phase-8-refunds-reconciliation.md).
