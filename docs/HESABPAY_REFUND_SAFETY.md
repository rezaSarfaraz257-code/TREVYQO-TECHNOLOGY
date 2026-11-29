# HesabPay Refund Safety and Operations

## Release boundary

The marketplace currently supports refund requests and staff review only. An approved request means **approved for provider follow-up**; it does not mean money has been returned. The application must not mark an order refunded, reverse its financial ledger, or report provider execution until HesabPay confirms a successful refund response and the result is reconciled.

Keep `HESABPAY_ENVIRONMENT=sandbox` and `HESABPAY_LIVE_PAYMENTS_ENABLED=false` until the separate production launch approval is recorded. Do not use a real wallet PIN or live funds in development, CI, issue comments, pull requests, or chat.

## Provider contract

The documented endpoint is:

- Method: `POST`
- Path: `/api/v1/hesab/refund/transaction`
- Authentication: `Authorization: API-KEY <server-side-api-key>`
- JSON body:
  - `hesab_transaction_id`: the original HesabPay transaction ID, not an order ID, session ID, or RRN.
  - `pin`: the original receiving wallet PIN encrypted using the API key.

HesabPay documents full-transaction refunds only. Partial refunds are not supported. The developer account must be the original receiver of the payment; a payment for which the merchant was only the sender cannot be refunded through this endpoint.

A successful HTTP status alone is insufficient. Require a valid JSON object with `success: true` and the documented successful result/status before recording provider success. Treat malformed, contradictory, or incomplete responses as unresolved and reconcile them.

## PIN encryption and secret handling

HesabPay specifies AES-256-CBC with PKCS#7 padding:

1. Encode the API key as UTF-8, take its first 32 bytes, and zero-pad to exactly 32 bytes.
2. Generate a fresh cryptographically random 16-byte IV for every request.
3. Encrypt the UTF-8 PIN with AES-256-CBC and PKCS#7 padding.
4. Base64-encode the concatenation `IV || ciphertext`.

The raw PIN must never be stored in the database, sent to the browser, included in a URL, written to logs/traces, placed in command-line arguments, or retained in a task payload. The API key must remain server-side. Collect a PIN only through a purpose-built, access-controlled server-side operation using a protected input channel; clear it from memory as soon as practical. Do not build or enable a refund execution endpoint until the encryption dependency, secret lifecycle, access controls, audit trail, and operational procedure have been reviewed.

## Mandatory execution controls

Before any future provider call:

1. Lock the refund request, order, and payment attempt in a consistent database transaction.
2. Verify the request is approved, not previously executed, and belongs to the same order and payment attempt.
3. Reconcile the original transaction with HesabPay from the server. Match the exact transaction ID, merchant receiving account, successful provider status, and received amount against the immutable order/payment snapshot.
4. Verify the merchant account was the receiver. Do not infer eligibility from a local `PAID` status alone.
5. Require an explicitly authorized staff operator and record the actor, timestamp, request ID, transaction ID, and non-secret result metadata.
6. Persist an execution-in-progress state before the network call so concurrent operators cannot submit the same refund.
7. Send the encrypted PIN only in the HTTPS request body. Never log request bodies or authorization headers.
8. Mark provider execution successful and post a balanced, immutable reversal journal only after a confirmed provider success. Preserve the original payment journal; never edit or delete it.
9. If the provider rejects the request, record a safe failure result without changing the order or ledger.
10. If the connection times out, the response is malformed, or the outcome is otherwise uncertain, move to a reconciliation-required state. **Do not automatically retry.** This endpoint has no idempotency key; check provider transaction/refund records and obtain an operator decision before any further action.

The state machine must distinguish at least: requested, approved, executing, succeeded, rejected/failed, and outcome-unknown/reconciliation-required. An approved request is not an execution state.

## Required tests before enabling execution

- Encryption uses a new IV for each call, produces valid AES-256-CBC/PKCS#7 output, and never returns or logs the raw PIN.
- Missing/short API keys and malformed PIN input fail before network access.
- The provider request uses the exact documented endpoint, server-side API-key header, HTTPS, bounded timeout, and no redirect following.
- HTTP 200 with `success: false`, missing status, malformed JSON, and unexpected response shapes never count as success.
- Full-refund-only and merchant-receiver checks fail closed.
- Concurrent execution attempts cannot issue two provider requests.
- Timeout and connection-loss cases remain unresolved and are never automatically retried.
- Ledger reversal is atomic, balanced, immutable, and idempotent after confirmed provider success only.
- PostgreSQL integration tests cover row locking and uniqueness constraints.

## Official references

- Refund Transaction: https://docs.hesab.com/api-reference/refund-transaction/
- Encrypt PIN: https://docs.hesab.com/api-reference/encrypt-pin/
- Check Transaction: https://docs.hesab.com/api-reference/check-transaction/
- Check and Refund Transactions: https://docs.hesab.com/quickstart/check-and-refund-transactions/
