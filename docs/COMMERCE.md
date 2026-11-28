# Commerce and order contract — Phase 2

## Scope

Phase 2 introduces the order domain and a safe checkout-intent endpoint. It does **not** claim to collect money or complete a purchase. Every new order starts as `awaiting_payment`. No client endpoint can mark an order paid, fulfilled, or refunded.

## Endpoints

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| POST | `/api/v1/orders/` | Required | Create an order from a published listing |
| GET | `/api/v1/orders/` | Required | List orders where the user is buyer or seller |
| GET | `/api/v1/orders/{uuid}/` | Required | Read an order as its buyer or seller |
| POST | `/api/v1/orders/{uuid}/cancel/` | Required, buyer only | Cancel an order still awaiting payment |

### Create order

Send an `Idempotency-Key` header containing a unique client-generated value (8–64 characters), and a JSON body:

```http
POST /api/v1/orders/
Authorization: Bearer <access-token>
Idempotency-Key: checkout-attempt-0001
Content-Type: application/json
```

```json
{ "listing_id": 42 }
```

The server reads the price, currency, title, item type, seller, and publication state from the database. The client cannot submit or override any commercial value.

- First successful request returns `201 Created`.
- A retry using the same key and same listing returns the original order with `200 OK`.
- Reusing the same key for a different listing returns `409 Conflict`.
- Missing or malformed idempotency keys return `400 Bad Request`.
- Unpublished, archived, suspended-seller, or inactive-category listings are not orderable.
- A seller cannot order their own listing.

## Snapshot and money invariants

The order stores an immutable snapshot of item title, item kind, unit price, currency, and quantity. Later listing edits do not rewrite historical order terms. Amounts are integer minor units; no floating-point values are accepted or calculated. Current checkout supports one listing and quantity one per order.

The unique database constraint on `(buyer, idempotency_key)` protects against duplicate order creation, including concurrent retries. Listing availability is rechecked under a database row lock during order creation.

## Order state

```text
awaiting_payment -> cancelled
```

The broader domain reserves `paid`, `fulfilled`, and `refunded` states for future verified payment and delivery workflows. They are not writable through the public API or Django Admin in this phase.

**Critical:** a successful order response means only that an unpaid order record exists. It is not a payment confirmation, receipt, or entitlement to download a digital product.

## Payment and delivery boundary

Payment provider selection and production integration are deferred until provider API access, account eligibility, jurisdiction, settlement, refund, webhook signature verification, replay protection, and reconciliation can be verified. No mock payment adapter or fake success callback is included.

Digital file storage, malware scanning, private object storage, signed download grants, download limits, service milestones, seller payouts, and dispute/refund operations are future phases. Do not deliver private files based solely on an order's existence.
