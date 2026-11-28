# Phase 7 — Financial Ledger & Seller Settlement Foundation

## Scope

Phase 7 introduces an internal, append-only, double-entry accounting ledger for verified marketplace payments. It records financial obligations; it does **not** move money.

## Accounting model

Every accepted HesabPay success webhook posts one journal for the order:

- Debit: provider clearing account for the verified gross payment.
- Credit: seller payable account for the seller net amount.
- Credit: platform revenue account for the configured platform fee, when non-zero.

The journal is balanced in AFN minor units. The invariant is:

`gross = seller_net + platform_fee`

`sum(debits) = sum(credits) = gross`

The platform fee is configured by `TREVYQO_PLATFORM_FEE_BPS` (basis points, 0–10,000). The default is **0 basis points**; no commercial fee is silently assumed. Set and disclose a fee policy before enabling a non-zero value.

## Idempotency and safety

- A journal is unique per order and provider transaction ID.
- The journal is posted in the same database transaction as the verified webhook state transition. If posting fails, the webhook transaction rolls back rather than marking the order paid without a ledger record.
- Only a succeeded HesabPay attempt with a matching immutable order amount, currency, and provider transaction ID can be posted.
- Journal and entry records are append-only through model save/delete guards and read-only Django Admin views.
- Seller API results are scoped to the authenticated seller profile.
- Seller balances are **payables recorded in the ledger**, not withdrawable cash or a promise of immediate settlement.
- No seller payout, bank transfer, wallet custody, refund, chargeback, or automated settlement is implemented.

## API

Authenticated seller endpoint:

`GET /api/v1/seller/ledger/`

Returns AFN payable balance, totals, and up to 50 recent seller-payable entries. A buyer without a seller profile receives 404. It is read-only.

## Operations

Read-only audit:

`python manage.py audit_financial_ledger --format json`

The audit checks journal debit/credit equality, gross amount agreement, minimum entry count, and account/journal currency agreement. It never repairs financial records.

## Configuration

`TREVYQO_PLATFORM_FEE_BPS=0`

Basis points are 1/100 of one percent. For example, 250 basis points is 2.5%. The default of zero preserves the full gross amount as seller payable until the platform's fee policy is explicitly decided.

## Required validation before production

- Review the fee policy and accounting treatment with a qualified accountant.
- Verify provider settlement reports against the clearing account and the configured merchant receiving account.
- Design and test refund/reversal journals before enabling refunds.
- Define seller identity, tax, sanctions, jurisdiction, payout eligibility, reserve, dispute, and chargeback policies before any payout feature.
- Add reconciliation against actual settlement bank statements.
- Complete concurrency and PostgreSQL integration tests in the deployment environment.

No live money movement is performed by this phase.
