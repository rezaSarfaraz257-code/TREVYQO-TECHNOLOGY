import json
from collections import defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Prefetch

from commerce.models import LedgerAccount, LedgerEntry, LedgerJournal, RefundRequest


class Command(BaseCommand):
    help = "Read-only structural and double-entry integrity audit for the marketplace ledger."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=500)
        parser.add_argument("--format", choices=("text", "json"), default="text")

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 5000:
            raise CommandError("--limit must be between 1 and 5000.")

        journals = (
            LedgerJournal.objects.select_related("order", "payment_attempt")
            .prefetch_related(
                Prefetch("entries", queryset=LedgerEntry.objects.select_related("account"))
            )
            .order_by("created_at", "id")[:limit]
        )
        items = []
        for journal in journals:
            entries = list(journal.entries.all())
            debit = sum(e.amount_minor_units for e in entries if e.side == LedgerEntry.Side.DEBIT)
            credit = sum(e.amount_minor_units for e in entries if e.side == LedgerEntry.Side.CREDIT)
            reasons = []
            if len(entries) < 2:
                reasons.append("insufficient_entries")
            if debit != credit or debit != journal.gross_minor_units:
                reasons.append("unbalanced_journal")
            if any(e.account.currency != journal.currency for e in entries):
                reasons.append("account_currency_mismatch")
            if journal.gross_minor_units != journal.order.total_minor_units:
                reasons.append("order_gross_mismatch")
            if journal.currency != journal.order.currency:
                reasons.append("order_currency_mismatch")
            if journal.payment_attempt.order_id != journal.order_id:
                reasons.append("payment_attempt_order_mismatch")
            if journal.payment_attempt.amount_minor_units != journal.gross_minor_units:
                reasons.append("payment_attempt_amount_mismatch")
            if journal.payment_attempt.currency != journal.currency:
                reasons.append("payment_attempt_currency_mismatch")
            if journal.payment_attempt.provider != journal.payment_attempt.Provider.HESABPAY:
                reasons.append("payment_attempt_provider_mismatch")
            if journal.payment_attempt.status != journal.payment_attempt.Status.SUCCEEDED:
                reasons.append("payment_attempt_not_succeeded")
            if journal.payment_attempt.provider_transaction_id != journal.provider_transaction_id:
                reasons.append("payment_attempt_transaction_mismatch")
            if journal.source != LedgerJournal.Source.HESABPAY_PAYMENT:
                reasons.append("journal_source_mismatch")

            by_type = defaultdict(lambda: {"debit": 0, "credit": 0})
            for entry in entries:
                by_type[entry.account.account_type][entry.side] += entry.amount_minor_units
            clearing = by_type["provider_clearing"]
            seller = by_type["seller_payable"]
            revenue = by_type["platform_revenue"]
            if clearing["debit"] != journal.gross_minor_units or clearing["credit"]:
                reasons.append("provider_clearing_entry_mismatch")
            if seller["credit"] != journal.seller_net_minor_units or seller["debit"]:
                reasons.append("seller_payable_entry_mismatch")
            seller_entries = [
                entry for entry in entries
                if entry.account.account_type == LedgerAccount.AccountType.SELLER_PAYABLE
            ]
            if (
                len(seller_entries) != 1
                or seller_entries[0].account.seller_id != journal.order.seller_id
            ):
                reasons.append("seller_payable_account_owner_mismatch")
            if revenue["credit"] != journal.platform_fee_minor_units or revenue["debit"]:
                reasons.append("platform_revenue_entry_mismatch")

            items.append({
                "journal_id": str(journal.id),
                "order_id": str(journal.order_id),
                "currency": journal.currency,
                "gross_minor_units": journal.gross_minor_units,
                "debit_minor_units": debit,
                "credit_minor_units": credit,
                "entry_count": len(entries),
                "status": "healthy" if not reasons else "integrity_error",
                "issues": reasons,
            })

        approved_refunds = RefundRequest.objects.filter(
            status=RefundRequest.Status.APPROVED,
            order__ledger_journal__isnull=False,
        ).order_by("requested_at")[:limit]
        refund_follow_up = [{
            "refund_request_id": str(refund.id),
            "order_id": str(refund.order_id),
            "amount_minor_units": refund.amount_minor_units,
            "currency": refund.currency,
            "status": "approved_pending_provider_confirmation_and_reversal",
        } for refund in approved_refunds]

        healthy = sum(item["status"] == "healthy" for item in items)
        report = {
            "read_only": True,
            "checked_journals": len(items),
            "healthy_journals": healthy,
            "journals_with_integrity_errors": len(items) - healthy,
            "approved_refunds_pending_execution_and_reversal": len(refund_follow_up),
            "journals": items,
            "refunds_requiring_follow_up": refund_follow_up,
            "automatic_ledger_changes": 0,
            "automatic_order_state_changes": 0,
            "provider_calls": 0,
        }
        if options["format"] == "json":
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
            return

        self.stdout.write("TREVYQO financial ledger integrity audit")
        self.stdout.write("READ ONLY: no provider calls and no database mutations.")
        self.stdout.write(
            f"Checked {len(items)} journals; healthy {healthy}; "
            f"integrity errors {len(items) - healthy}; "
            f"approved refunds awaiting follow-up {len(refund_follow_up)}"
        )
        for item in items:
            self.stdout.write(
                f"  journal={item['journal_id']} status={item['status']} "
                f"issues={','.join(item['issues']) or 'none'}"
            )
