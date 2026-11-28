# Phase 9 — Financial Ledger Integrity Audit

## Purpose

Phase 9 strengthens the existing read-only ledger audit. It checks structural completeness, debit/credit equality, account-type allocation, currency consistency, and agreement between journal, order, and payment-attempt snapshots.

## Run

```bash
python manage.py audit_financial_ledger --format text --limit 500
python manage.py audit_financial_ledger --format json --limit 500
```

The limit must be between 1 and 5,000. JSON output is suitable for scheduled monitoring and operator review.

## Checks

- At least two entries exist per journal.
- Total debits equal total credits and equal journal gross.
- Provider-clearing debit equals gross.
- Seller-payable credit equals seller net.
- Platform-revenue credit equals platform fee.
- Every entry account currency equals journal currency.
- Journal gross/currency match the order snapshot.
- Payment attempt belongs to the same order and matches journal amount/currency.
- Approved refund requests are surfaced as awaiting provider confirmation and reversal follow-up.

## Safety

- Read-only database queries only.
- No provider API calls.
- No automatic ledger repair or journal mutation.
- No order status transitions.
- No refund, payout, settlement, or transfer execution.
- Findings are diagnostic; operators must investigate through a separately reviewed, append-only accounting procedure.

This audit does not prove that provider funds have settled into a bank account.
