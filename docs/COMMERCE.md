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

## Cross-origin browser contract

The API accepts browser origins only from the explicit `CORS_ALLOWED_ORIGINS` allowlist; wildcard origins are not supported. For order creation, payment initiation, and refund submission, the CORS preflight must preserve django-cors-headers' default allowed headers and additionally permit `Idempotency-Key`. An allowed browser origin must be able to preflight `POST` with `Authorization`, `Content-Type`, and `Idempotency-Key`; an unlisted origin must not receive `Access-Control-Allow-Origin`. The regression suite covers all three commerce write routes. A successful preflight only authorizes the browser to send the request: JWT authentication, buyer ownership checks, request validation, and idempotency enforcement remain mandatory.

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

HesabPay hosted checkout and verified webhook processing are implemented behind a provider adapter. A verified provider event is the only path that can mark an order paid. Keep live payments disabled until merchant onboarding, sandbox evidence, jurisdiction, settlement, reconciliation, and production approval are complete. No browser redirect or client-supplied field proves payment success.

Digital file delivery is separately gated by private storage, malware-scan readiness, paid/fulfilled order state, buyer ownership, and download-limit checks. Seller payouts are not enabled.

## Refund request status API

The authenticated buyer may read or submit a refund request at:

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| GET | `/api/v1/orders/{uuid}/refunds/` | Order buyer | Read the refund request and execution status |
| POST | `/api/v1/orders/{uuid}/refunds/` | Order buyer | Create or idempotently retry a refund request |

The API deliberately distinguishes **an order the caller cannot access** from **an accessible order that has no refund request**:

- Existing order not owned by the caller, or missing order: `404` with `{"code":"order_not_found","detail":"Order not found."}`. The same response prevents disclosure of another buyer's order/refund existence.
- Accessible order with no refund request: `404` with `{"code":"refund_request_not_found","detail":"No refund request exists."}`. This is an intentional absence response, not a missing route. The current frontend maps this exact detail to a null refund state.
- Existing request: `200` with the stable refund payload, including request ID, order ID, amount, currency, reason, review status, timestamps, review note, execution status, and provider refund transaction reference when present.
- New request: `201`; an idempotent retry by the same buyer returns `200`.
- Reusing a buyer's idempotency key for a different refund is a `409` conflict.

Refund review states are `requested`, `approved`, and `rejected`. Execution is separate from review: `executing`, `succeeded`, `rejected`, or `unknown` (reconciliation required). An approved request does not mean money was refunded. The `provider_refund_executed` field is true only when the provider-confirmed refund transaction matches the execution and a corresponding immutable ledger reversal exists with matching order/payment snapshots and balanced debit/credit entries. An execution status alone is not sufficient to claim that funds were refunded. Unknown outcomes are never automatically retried.

All status reads are buyer-scoped. Staff review/execution routes require staff authorization. No live refund, seller payout, or transfer is enabled by this API contract.
