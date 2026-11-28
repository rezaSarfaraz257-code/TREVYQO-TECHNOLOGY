import json
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from commerce.models import LedgerJournal
from commerce.providers.hesabpay import HesabPayError, get_transaction_detail


class Command(BaseCommand):
    help = "Read-only reconciliation of paid HesabPay transactions against ledger snapshots."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--format", choices=("text", "json"), default="text")

    @staticmethod
    def amount_to_minor_units(value):
        if isinstance(value, bool) or value is None:
            return None
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        if not amount.is_finite() or amount <= 0:
            return None
        minor = amount * Decimal(100)
        return int(minor) if minor == minor.to_integral_value() else None

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 500:
            raise CommandError("--limit must be between 1 and 500.")
        if not getattr(settings, "HESABPAY_API_KEY", "").strip():
            raise CommandError("HESABPAY_API_KEY is required for provider reconciliation.")

        merchant_account = getattr(settings, "HESABPAY_MERCHANT_ACCOUNT_NUMBER", "").strip()
        journals = LedgerJournal.objects.select_related(
            "order", "payment_attempt"
        ).filter(
            source=LedgerJournal.Source.HESABPAY_PAYMENT
        ).order_by("created_at")[:limit]

        results = []
        for journal in journals:
            attempt = journal.payment_attempt
            item = {
                "journal_id": str(journal.id),
                "order_id": str(journal.order_id),
                "payment_attempt_id": str(attempt.id),
                "provider_transaction_id": journal.provider_transaction_id,
                "provider_lookup": "not_attempted",
                "provider_status_raw": None,
                "provider_receiver_matches": False,
                "provider_amount_minor_units": None,
                "provider_amount_matches": False,
                "ledger_amount_matches_order": (
                    journal.gross_minor_units == journal.order.total_minor_units
                    and journal.currency == journal.order.currency
                    and journal.gross_minor_units == attempt.amount_minor_units
                ),
                "decision": "manual_review_required",
            }
            try:
                details = get_transaction_detail(journal.provider_transaction_id)
            except HesabPayError as exc:
                item["provider_lookup"] = type(exc).__name__
                results.append(item)
                continue

            received_id = details.get("hesab_transaction_id")
            received_account = details.get("to_account_number")
            received_amount = self.amount_to_minor_units(details.get("amount"))
            receiver_matches = bool(
                merchant_account
                and isinstance(received_account, str)
                and received_account == merchant_account
            )
            amount_matches = received_amount == journal.gross_minor_units
            transaction_matches = received_id == journal.provider_transaction_id
            item.update({
                "provider_lookup": "found",
                "provider_status_raw": details.get("status"),
                "provider_receiver_matches": receiver_matches,
                "provider_amount_minor_units": received_amount,
                "provider_amount_matches": amount_matches,
                "provider_transaction_id_matches": transaction_matches,
                "decision": (
                    "matched_for_operator_review"
                    if receiver_matches and amount_matches and transaction_matches
                    and item["ledger_amount_matches_order"]
                    else "manual_review_required"
                ),
            })
            results.append(item)

        matched = sum(item["decision"] == "matched_for_operator_review" for item in results)
        report = {
            "read_only": True,
            "provider": "hesabpay",
            "merchant_receiver_configured": bool(merchant_account),
            "checked_journals": len(results),
            "matched_for_operator_review": matched,
            "manual_review_required": len(results) - matched,
            "items": results,
            "automatic_ledger_changes": 0,
            "automatic_order_state_changes": 0,
            "refunds_executed": 0,
        }
        if options["format"] == "json":
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
            return

        self.stdout.write("TREVYQO financial reconciliation")
        self.stdout.write("READ ONLY: provider status is reported raw and never changes accounting state.")
        self.stdout.write(
            f"Checked: {len(results)}; matched for operator review: {matched}; "
            f"manual review required: {len(results) - matched}"
        )
        for item in results:
            self.stdout.write(
                f"  journal={item['journal_id']} order={item['order_id']} "
                f"lookup={item['provider_lookup']} decision={item['decision']}"
            )
