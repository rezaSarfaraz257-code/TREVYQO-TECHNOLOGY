# Phase 8 — Refund Request Controls & Financial Reconciliation

## Scope

Phase 8 adds a controlled full-refund request and review workflow plus read-only comparison of HesabPay transaction details against the marketplace's double-entry ledger.

This phase does **not** call a refund endpoint, move funds, create a reversal journal, or change a paid order to refunded. Those actions require provider-specific refund confirmation and a separately reviewed reversal accounting design.

## Buyer refund request

Authenticated buyer endpoint:

`POST /api/v1/orders/{order_id}/refunds/`

Headers:

`Idempotency-Key: <8–64 characters>`

Body:

`{"reason":"A clear reason for the refund request" }`

Rules:
- Only the order's buyer can request or read the request.
- The order must be paid or fulfilled.
- A verified ledger journal must exist and match the order's amount and currency.
- Only a full refund request is supported; amount is taken from the immutable ledger gross, never from the client.
- One refund request is allowed per order.
- Repeated requests with the same idempotency key return the original record.
- A different key cannot create a second refund for the same order.

## Staff review

Staff-only endpoint:

`POST /api/v1/staff/refunds/{refund_id}/review/`

Body:

`{"decision":"approved","note":"Approved for manual provider review"}`

Decisions are `approved` or `rejected`. A requester cannot review their own request. Every decision creates an append-only review event.

**Approved means approved for manual provider processing only. It does not mean a refund was sent or received.** The order remains paid/fulfilled and the original ledger entries remain unchanged. Staff must separately verify the provider refund in the merchant portal. No provider refund API is invoked by this phase.

## Provider-to-ledger reconciliation

Run:

`python manage.py reconcile_financial_ledger --format json --limit 100`

For each posted HesabPay payment, the command retrieves transaction details and compares:
- transaction ID,
- merchant receiving account,
- provider-reported amount against the ledger gross,
- ledger gross against the order and payment-attempt snapshots.

The provider's raw status field is reported without interpreting its numeric meaning. Exact matches are only `matched_for_operator_review`; they are not proof of bank settlement and do not change accounting state. Any missing credentials, provider error, missing merchant receiver setting, or mismatch remains a manual-review outcome.

## Safety guarantees

- No automated refund, payout, transfer, custody, or settlement execution.
- No automatic order-state transition to `refunded`.
- No automatic ledger reversal or mutation of original journals.
- Refund decisions are audited; review events are immutable.
- Buyer and staff endpoints enforce role boundaries.
- Provider reconciliation is read-only and reports zero automatic ledger/order changes.

## Production gates

Before enabling actual refunds:
1. Confirm HesabPay's current refund API contract, authentication/encrypted PIN requirements, amount semantics, idempotency limitations, and refund status lifecycle using merchant sandbox credentials.
2. Design a provider-refund attempt state machine with unknown-outcome handling and provider transaction ID uniqueness.
3. Add a reversal journal that supports partial/full refunds, fee treatment, seller payable debits, platform revenue reversals, and cumulative-refund caps.
4. Verify webhook or provider polling evidence before marking an order refunded.
5. Reconcile refunds against merchant settlement reports and obtain accounting/legal review.
6. Test concurrency and locking against PostgreSQL, not only SQLite.

No live money movement is performed by this phase.
