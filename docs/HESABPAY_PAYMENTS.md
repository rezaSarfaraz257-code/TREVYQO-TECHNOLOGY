# HesabPay payments — Phase 4

## Provider selection and prerequisites

The first provider adapter targets the official HesabPay hosted-checkout API. The integration uses the provider's documented sandbox and production API hosts, server-side API-key authentication, hosted payment sessions, signature-verification endpoint, and payment-success/failure webhook formats.

Before sandbox or production requests can succeed, the merchant must obtain an active HesabPay merchant/developer account and API key. A personal wallet alone is not an API credential. The published developer onboarding guide describes approval of business information before developer-portal access; confirm current business-license and onboarding requirements directly with HesabPay.

Never commit `HESABPAY_API_KEY`, wallet PINs, or other credentials. Configure them only as server-side environment secrets.

## Configuration

| Variable | Required | Purpose |
|---|---|---|
| `HESABPAY_ENVIRONMENT` | No; defaults to `sandbox` | `sandbox` or `production`; selects a fixed official API host |
| `HESABPAY_API_KEY` | Yes for checkout and webhook verification | Server-side merchant API key |
| `HESABPAY_VERIFIED_DOMAIN` | Required in production when redirect URLs are used | Verified merchant hostname, without scheme or path |
| `HESABPAY_SUCCESS_URL` | Optional | Customer-facing success return URL |
| `HESABPAY_FAILURE_URL` | Optional | Customer-facing failure return URL |

Sandbox uses `https://api-sandbox.hesab.com`; production uses `https://api.hesab.com`. The backend does not accept an arbitrary API base URL. Production redirect URLs must use HTTPS and their hostname must match `HESABPAY_VERIFIED_DOMAIN` or one of its subdomains, in addition to satisfying HesabPay's verified-domain rules. Never put the API key in React/Vite environment variables or browser requests.

## API

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| POST | `/api/v1/orders/{uuid}/payments/` | Authenticated order buyer | Create or resume a hosted payment attempt |
| GET | `/api/v1/orders/{uuid}/payments/` | Authenticated order buyer | View payment attempts for that order |
| POST | `/api/v1/webhooks/hesabpay/` | Provider signature verification | Receive validation challenges and payment events |

### Start checkout

Send `Idempotency-Key` (8–64 characters). The server derives amount, currency, item title, and merchant reference from the saved order. It sends the payment-attempt UUID as HesabPay's `user_id`, and the order UUID as the item ID.

HesabPay's current hosted checkout contract is AFN-denominated, accepts up to 20 line items, and limits the total session amount to 999,999.99 AFN. This marketplace currently creates one-item orders, so the adapter accepts AFN only and rejects amounts above 99,999,999 minor units. The backend stores money as integer minor units and converts only at the provider JSON boundary.

- First successful session creation returns `201` with the hosted checkout URL and expiry.
- Retrying the same idempotency key returns the same unexpired session.
- A second active session for the same order is blocked.
- A timed-out or malformed provider response becomes `unknown`; the backend does not automatically create another session because the provider may already have created one.
- An expired session can be replaced with a new idempotency key.
- An unknown or review-required attempt blocks automatic retry until reconciled.

HesabPay sessions expire 15 minutes after creation. Browser success/failure redirects are for customer messaging only and never mark an order paid.

## Webhook trust and state transitions

The webhook handler:

1. Verifies the supplied signature and timestamp through HesabPay's server-side signature-verification endpoint using the API key.
2. Acknowledges a signed `webhook.validation` challenge without touching an order.
3. Locates the exact payment attempt using the merchant-supplied `user_id`.
4. Checks the optional session ID, exact amount in minor units, currency, success status code, and provider transaction ID.
5. Records a normalized event digest and unique provider transaction reference.
6. Updates the order only when it is still `awaiting_payment` and a verified payment-success event matches the saved attempt.

Payment-success events are idempotent by provider transaction ID. Retries with a fresh signature/timestamp do not create a second fulfillment. A payment-failure event cannot downgrade a paid order. A failure at the `merchant_transfer` stage is marked `review_required`, because the card may already have been charged even if merchant settlement failed.

The order can become `paid` only through this verified server-side webhook path. No browser redirect, client field, Django Admin action, or public API can set that state.

## Reconciliation and marketplace limits

HesabPay provides a transaction-lookup API for reconciliation. The current adapter does not automatically settle unknown outcomes or issue refunds. Unknown/review-required attempts need a deliberate reconciliation process before another payment is attempted. Do not blindly retry a timed-out payment or refund.

Multi-vendor transfers, seller payouts, partial refunds, and automatic refund workflows are not enabled. The provider's published refund API requires the original receiver's encrypted wallet PIN and does not support partial refunds; that capability is intentionally outside this phase.

## Production readiness

- No merchant API key or real HesabPay merchant account is connected in this repository.
- CI tests validate request construction, signature-verification flow, webhook replay behavior, amount checks, and order transitions using isolated test doubles; they do not represent a live payment.
- Before production: complete merchant onboarding, verify the production domain, configure secrets, perform sandbox end-to-end payments, register the webhook, verify a real notification, test reconciliation, and obtain operational approval.
- Keep API keys server-side, rotate them if exposed, and never log raw webhook bodies, signatures, wallet PINs, or credentials.
