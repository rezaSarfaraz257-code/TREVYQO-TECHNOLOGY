# Agent 3 — Commerce & Financial Security Audit (2026-12-01)

## Scope and baseline

- Repository: `rezaSarfaraz257-code/TREVYQO-TECHNOLOGY`
- Reviewed baseline: `main` at `540a1d76c7d6714bd62fb0e9816ecc8aeae9f17f`
- Work branch created from that baseline: `phase12/agent-3-commerce-completion`
- Primary review areas: `Backend/commerce/models.py`, `views.py`, `payment_services.py`, `payment_views.py`, `providers/hesabpay.py`, `ledger_services.py`, `refund_services.py`, financial migrations, and payment/ledger/refund/reconciliation tests.
- This is an initial source review, not a completed production security assessment. No production credentials, provider calls, database changes, or live financial operations were used.

## Existing controls confirmed in source

1. Checkout creates an order from server-side listing values, stores a purchase snapshot, enforces buyer/idempotency uniqueness, locks the listing during creation, and prevents self-purchase.
2. Order access is scoped to the buyer or the seller associated with the order. Payment history and refund request access are buyer-scoped.
3. Payment attempts are idempotent per order, and unresolved/unknown attempts block another attempt. Checkout is AFN-only and bounded by the provider amount limit.
4. Browser return navigation is not the payment authority. The backend only transitions an order to paid after provider signature verification and matching provider transaction, amount, currency, and attempt references.
5. Webhook events have unique provider transaction/session identities, immutable application-level records, and PostgreSQL append-only constraints in the migration history. Duplicate/conflicting callbacks are checked rather than blindly acknowledged.
6. Payment state transition and ledger posting share a database transaction. Ledger posting validates the succeeded attempt and immutable order snapshot, posts clearing debit plus seller-payable/platform-revenue credits, checks balance, and verifies persisted legs on retries.
7. Refund requests are full-refund-only, buyer-scoped, idempotent, and staff-reviewed. Review events and ledger reversal records are append-only. Provider refund execution is sandbox-only and disabled by configuration unless explicitly enabled; ambiguous outcomes are held for reconciliation rather than automatically retried.
8. HesabPay API origins and checkout origins are exact-host validated; provider redirects are disabled for authenticated API requests. API credentials remain server-side.
9. Live payment capture remains disabled by default. The README explicitly identifies external launch gates; repository CI alone cannot satisfy merchant onboarding, settlement, legal, accounting, or operational evidence.

## Material gaps against Agent 3 mission

### P1 — Commerce breadth is intentionally MVP-limited

- The current order constraint is one listing and quantity one. There is no general multi-line cart/checkout aggregate.
- No product-variant or stock-reservation/inventory subsystem was found in the reviewed commerce models.
- The current order lifecycle does not implement a complete seller fulfillment, buyer acceptance, dispute, or chargeback workflow.
- These are product-scope gaps, not evidence that the existing single-listing checkout is unsafe. They need explicit domain/API design and Agent 1 coordination before implementation.

### P1 — Provider independence is not yet implemented

- `PaymentAttempt.Provider`, webhook processing, ledger posting, reconciliation, and refund services are HesabPay-specific.
- The provider module is a concrete HesabPay client, not yet a stable provider-neutral adapter/normalization contract.
- Do not add a speculative provider or fake sandbox. Introduce a typed adapter boundary only when its contract can preserve provider-specific evidence, idempotency, and unknown-outcome semantics.

### P1 — International money and compliance readiness is preparatory only

- Checkout, webhook validation, ledger posting, and refund execution currently enforce AFN. The ledger uses integer minor units and is not yet currency-exponent aware.
- No reviewed implementation provides configurable currency precision, tax calculation, regional address validation, or jurisdiction-specific compliance policy.
- The README correctly describes the product as pre-launch and requires independent legal/accounting review. Do not represent the platform as globally compliant.

### P1 — Refund execution remains operationally constrained

- Refund execution is a HesabPay-specific, full-refund sandbox path with staff controls and a receiver PIN. It is not a generic refund-provider interface or a production refund capability.
- No partial refunds, cumulative partial-refund cap, chargeback handling, or automated seller payout/settlement are present.
- Keep live refunds disabled until the provider's current contract, credentials, sandbox evidence, accounting treatment, and independent approval are documented.

### P2 — Evidence still required

- At the initial audit stage, workflow evidence was not yet available. Subsequent Phase 12 validation on head `d1f1b775ae20cc128775b66ad2f1fe552b360fee` completed successfully: backend test suite, Django checks, PostgreSQL migrations/integration suite, frontend typecheck/lint/build, and the repository security workflows all passed.
- These CI results validate the current branch head only; they do not replace a real HesabPay sandbox end-to-end run, provider-side webhook delivery, merchant settlement reconciliation, PostgreSQL restore drill, or independent accounting/security review.
- A real HesabPay sandbox end-to-end run, provider-side webhook delivery, merchant settlement reconciliation, PostgreSQL restore drill, and independent accounting/security review remain external acceptance evidence.

## Change policy for the next implementation pass

- Preserve all existing financial rows and migration history; never rewrite or delete historical journals/events.
- Avoid modifying `Frontend/` or DevOps-owned configuration.
- Coordinate any model/API contract changes with Agent 1 before implementation.
- Add forward-only migrations and regression tests for each invariant.
- Keep all live payment/refund gates closed.
- Do not merge until targeted tests and the complete CI workflow pass on the exact branch head.

## Initial conclusion

The repository already contains substantial, defensive AFN/HesabPay checkout, webhook, ledger, reconciliation, and sandbox refund machinery. The highest-value next work is a narrowly scoped provider-neutral adapter boundary and additional regression coverage, while treating cart/variants/inventory, multi-currency, disputes, tax, and settlement as explicit future domain work. This audit alone is not a production approval or a merge-readiness claim.


## Implementation update — payment-attempt integrity hardening

The branch now adds a narrow financial-integrity safeguard without changing frontend, DevOps, provider credentials, payment activation, or existing financial rows:

- `PaymentAttempt.save()` rejects changes to the immutable purchase/payment snapshot: order, provider, idempotency key, amount in minor units, and currency.
- Provider session ID, provider transaction ID, and checkout URL are write-once. Expiry remains mutable lifecycle metadata so an expired provider session can be recorded.
- Migration `0013_payment_attempt_snapshot_guard` installs a PostgreSQL trigger enforcing the same invariants below the Django model layer, protecting against direct SQL and bulk ORM updates.
- Regression tests cover model-level tampering, write-once provider references, PostgreSQL direct-SQL rejection, and the existing ledger mismatch detector using an intentionally corrupted legacy-row fixture.
- No historical financial data is rewritten. The migration is forward-only in effect and has a reversible trigger removal for controlled rollback.

Validation status: the Phase 12 head's backend suite, Django checks, PostgreSQL migration/integration suite, frontend typecheck/lint/build, and security workflows completed successfully in GitHub Actions. These automated checks do not constitute production approval or substitute for external provider, settlement, restore, accounting, and security evidence.


## Phase 12 follow-up — ForeignKey update alias hardening

- Normalized Django model field names and attnames before evaluating `update_fields`, closing a model-layer bypass where `update_fields=["order"]` could otherwise evade the immutable `order_id` comparison on non-PostgreSQL databases.
- Added a regression test attempting to reassign a payment attempt to a different order through the ForeignKey field name; the save must raise `ValidationError` and the persisted order association must remain unchanged.
- The PostgreSQL trigger continues to enforce the same invariant for direct SQL and bulk updates.
- This change touches only Agent 3 commerce model/tests/docs. No frontend, DevOps, tenancy-owned files, provider credentials, payment activation, or existing financial rows are changed.

Validation on exact head `d1f1b775ae20cc128775b66ad2f1fe552b360fee`: GitHub Actions reports successful backend tests and Django checks, PostgreSQL migrations and integration tests, frontend typecheck/lint/build, and security gates. The PR still requires final integration with the latest `main` before merge; no live payment/refund activation or production-readiness claim is implied.
