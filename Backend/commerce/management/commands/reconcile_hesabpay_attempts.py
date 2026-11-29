import json
import os
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from commerce.models import PaymentAttempt, PaymentEvent
from commerce.providers.hesabpay import HesabPayError, get_transaction_detail


class Command(BaseCommand):
    help = "Read-only HesabPay transaction lookup for manual payment reconciliation."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=25)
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
        if not 1 <= limit <= 100:
            raise CommandError("--limit must be between 1 and 100.")
        if not getattr(settings, "HESABPAY_API_KEY", "").strip():
            raise CommandError("HESABPAY_API_KEY is required for transaction lookup.")

        now = timezone.now()
        attempts = PaymentAttempt.objects.select_related("order").filter(
            Q(status__in=[
                PaymentAttempt.Status.UNKNOWN,
                PaymentAttempt.Status.REVIEW_REQUIRED,
            ])
            | Q(
                status=PaymentAttempt.Status.PENDING,
                expires_at__lt=now,
            )
            | Q(
                status=PaymentAttempt.Status.INITIALIZING,
                created_at__lt=now - timedelta(minutes=2),
            )
        ).order_by("created_at")[:limit]

        merchant_account = getattr(settings, "HESABPAY_MERCHANT_ACCOUNT_NUMBER", "").strip()
        results = []
        for attempt in attempts:
            transaction_id = attempt.provider_transaction_id or PaymentEvent.objects.filter(
                attempt=attempt, transaction_id__isnull=False
            ).order_by("-received_at").values_list("transaction_id", flat=True).first()
            item = {
                "attempt_id": str(attempt.id),
                "order_id": str(attempt.order_id),
                "attempt_status": attempt.status,
                "transaction_id": transaction_id,
                "provider_lookup": "not_attempted",
                "provider_status": None,
                "receiver_account_verified": False,
                "received_amount_minor_units": None,
                "matches_order_amount_snapshot": None,
                "decision": "manual_review_required",
            }
            if not transaction_id:
                item["provider_lookup"] = "missing_transaction_id"
                results.append(item)
                continue

            try:
                details = get_transaction_detail(transaction_id)
            except HesabPayError as exc:
                item["provider_lookup"] = type(exc).__name__
                results.append(item)
                continue

            received_id = details.get("hesab_transaction_id")
            received_account = details.get("to_account_number")
            provider_status = details.get("status")
            configured_success_status = os.environ.get(
                "HESABPAY_SUCCESS_TRANSACTION_STATUS", ""
            ).strip()
            # HesabPay explicitly distinguishes a found transaction from its
            # payment status. Never infer success from lookup success or from
            # an illustrative provider status value: require an operator-
            # configured, exact status mapping and reject bool/float coercion.
            status_matches = (
                isinstance(configured_success_status, str)
                and configured_success_status.isdecimal()
                and not isinstance(provider_status, bool)
                and (
                    (isinstance(provider_status, int)
                     and str(provider_status) == configured_success_status)
                    or (
                        isinstance(provider_status, str)
                        and provider_status.isdecimal()
                        and provider_status == configured_success_status
                    )
                )
            )
            received_minor = self.amount_to_minor_units(details.get("amount"))
            # HesabPay documents that the amount received by the merchant can
            # differ from the checkout total (fees or split transfers). Only
            # compare against the order snapshot when the merchant explicitly
            # attests that this integration receives the full checkout amount.
            receiver_amount_mode = os.environ.get(
                "HESABPAY_RECEIVED_AMOUNT_MATCH_MODE", ""
            ).strip()
            expected_receiver_minor = (
                attempt.amount_minor_units
                if receiver_amount_mode == "checkout_total"
                else None
            )
            account_matches = bool(
                merchant_account
                and isinstance(received_account, str)
                and received_account == merchant_account
            )
            amount_matches = (
                expected_receiver_minor is not None
                and received_minor == expected_receiver_minor
            )
            transaction_matches = received_id == transaction_id
            item.update({
                "provider_lookup": "found",
                "provider_status": provider_status,
                "provider_status_verified": status_matches,
                "receiver_account_verified": account_matches,
                "received_amount_minor_units": received_minor,
                "expected_receiver_amount_minor_units": expected_receiver_minor,
                "receiver_amount_match_mode": receiver_amount_mode or None,
                "matches_expected_receiver_amount": amount_matches,
                "transaction_id_matches": transaction_matches,
                "decision": (
                    "candidate_for_manual_confirmation"
                    if status_matches and account_matches and amount_matches and transaction_matches
                    else "manual_review_required"
                ),
            })
            results.append(item)

        report = {
            "generated_at": now.isoformat(),
            "read_only": True,
            "provider": "hesabpay",
            "merchant_receiver_configured": bool(merchant_account),
            "checked_count": len(results),
            "items": results,
            "automatic_payment_state_changes": 0,
        }
        if options["format"] == "json":
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
            return

        self.stdout.write(f"HesabPay reconciliation lookup — {report['generated_at']}")
        self.stdout.write("READ ONLY: provider lookup results never mark orders paid.")
        self.stdout.write(f"Checked attempts: {len(results)}")
        for item in results:
            self.stdout.write(
                f"  {item['attempt_id']} order={item['order_id']} "
                f"lookup={item['provider_lookup']} decision={item['decision']}"
            )
