import json
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from commerce.models import DigitalAsset, Order, PaymentAttempt, PaymentEvent


class Command(BaseCommand):
    help = "Read-only operational audit for payment reconciliation and digital-asset scanning."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--stale-minutes", type=int, default=15)
        parser.add_argument("--format", choices=("text", "json"), default="text")

    def handle(self, *args, **options):
        limit = options["limit"]
        stale_minutes = options["stale_minutes"]
        if not 1 <= limit <= 1000:
            raise CommandError("--limit must be between 1 and 1000.")
        if not 1 <= stale_minutes <= 1440:
            raise CommandError("--stale-minutes must be between 1 and 1440.")

        now = timezone.now()
        stale_before = now - timedelta(minutes=stale_minutes)
        unresolved = (
            PaymentAttempt.objects.select_related("order")
            .filter(
                Q(status__in=[
                    PaymentAttempt.Status.INITIALIZING,
                    PaymentAttempt.Status.UNKNOWN,
                    PaymentAttempt.Status.REVIEW_REQUIRED,
                ])
                | Q(
                    status=PaymentAttempt.Status.PENDING,
                    expires_at__lt=now,
                )
            )
            .order_by("created_at")
        )
        payment_rows = [
            {
                "attempt_id": str(attempt.id),
                "order_id": str(attempt.order_id),
                "status": attempt.status,
                "failure_code": attempt.failure_code,
                "amount_minor_units": attempt.amount_minor_units,
                "currency": attempt.currency,
                "provider_session_id": attempt.provider_session_id,
                "provider_transaction_id": attempt.provider_transaction_id,
                "created_at": attempt.created_at.isoformat(),
                "updated_at": attempt.updated_at.isoformat(),
            }
            for attempt in unresolved[:limit]
        ]

        stale_assets = DigitalAsset.objects.filter(
            Q(scan_status=DigitalAsset.ScanStatus.PENDING, created_at__lt=stale_before)
            | (
                Q(scan_status=DigitalAsset.ScanStatus.SCANNING)
                & (Q(scan_started_at__lt=stale_before) | Q(scan_started_at__isnull=True))
            )
        ).order_by("created_at")
        asset_rows = [
            {
                "asset_id": str(asset.id),
                "listing_id": asset.listing_id,
                "scan_status": asset.scan_status,
                "created_at": asset.created_at.isoformat(),
                "scan_started_at": asset.scan_started_at.isoformat() if asset.scan_started_at else None,
            }
            for asset in stale_assets[:limit]
        ]

        inconsistent_successes = list(
            PaymentAttempt.objects.filter(
                status=PaymentAttempt.Status.SUCCEEDED
            ).exclude(order__status__in=[Order.Status.PAID, Order.Status.FULFILLED])
            .values_list("id", "order_id")[:limit]
        )
        unverified_events = PaymentEvent.objects.filter(signature_verified=False).count()

        report = {
            "generated_at": now.isoformat(),
            "read_only": True,
            "payment_reconciliation": {
                "unresolved_count": unresolved.count(),
                "items": payment_rows,
                "succeeded_attempts_with_unpaid_orders": [
                    {"attempt_id": str(attempt_id), "order_id": str(order_id)}
                    for attempt_id, order_id in inconsistent_successes
                ],
                "unverified_payment_event_count": unverified_events,
                "automatic_payment_state_changes": 0,
            },
            "asset_scanning": {
                "stale_count": stale_assets.count(),
                "items": asset_rows,
                "automatic_scan_state_changes": 0,
            },
        }

        if options["format"] == "json":
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
            return

        self.stdout.write(f"Commerce operations audit — {report['generated_at']}")
        self.stdout.write("READ ONLY: no payment or asset state was changed.")
        self.stdout.write(
            f"Payments requiring reconciliation: {report['payment_reconciliation']['unresolved_count']}"
        )
        for item in payment_rows:
            self.stdout.write(
                f"  {item['attempt_id']} order={item['order_id']} "
                f"status={item['status']} reason={item['failure_code'] or '-'}"
            )
        self.stdout.write(
            "Succeeded attempts with unpaid orders: "
            f"{len(inconsistent_successes)}"
        )
        self.stdout.write(
            f"Stale asset scans: {report['asset_scanning']['stale_count']}"
        )
        for item in asset_rows:
            self.stdout.write(
                f"  {item['asset_id']} listing={item['listing_id']} "
                f"status={item['scan_status']}"
            )
        self.stdout.write(
            f"Unverified payment events: {unverified_events}"
        )
