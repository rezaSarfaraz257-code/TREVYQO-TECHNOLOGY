import subprocess
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from commerce.models import DigitalAsset


class Command(BaseCommand):
    help = "Scan private digital assets with ClamAV; scanner errors fail closed."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1 or limit > 1000:
            raise CommandError("--limit must be between 1 and 1000.")

        binary = getattr(settings, "CLAMDSCAN_BINARY", "clamdscan")
        stale_before = timezone.now() - timedelta(minutes=15)
        candidates = list(
            DigitalAsset.objects.filter(
                Q(scan_status=DigitalAsset.ScanStatus.PENDING)
                | Q(
                    scan_status=DigitalAsset.ScanStatus.SCANNING,
                    scan_started_at__lt=stale_before,
                )
            ).order_by("created_at").values_list("id", flat=True)[:limit]
        )

        clean = infected = errors = 0
        for asset_id in candidates:
            with transaction.atomic():
                asset = DigitalAsset.objects.select_for_update().get(pk=asset_id)
                reclaimable = (
                    asset.scan_status == DigitalAsset.ScanStatus.PENDING
                    or (
                        asset.scan_status == DigitalAsset.ScanStatus.SCANNING
                        and asset.scan_started_at
                        and asset.scan_started_at < stale_before
                    )
                )
                if not reclaimable or not asset.is_active:
                    continue
                claimed_at = timezone.now()
                asset.scan_status = DigitalAsset.ScanStatus.SCANNING
                asset.scan_started_at = claimed_at
                asset.save(update_fields=["scan_status", "scan_started_at"])
                path = asset.file.path

            try:
                result = subprocess.run(
                    [binary, "--no-summary", "--fdpass", path],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if result.returncode == 0:
                    final_status = DigitalAsset.ScanStatus.READY
                elif result.returncode == 1:
                    final_status = DigitalAsset.ScanStatus.REJECTED
                else:
                    final_status = DigitalAsset.ScanStatus.PENDING
                    errors += 1
            except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
                final_status = DigitalAsset.ScanStatus.PENDING
                errors += 1
                self.stderr.write(f"Asset {asset_id}: scanner unavailable/error ({exc}).")

            with transaction.atomic():
                asset = DigitalAsset.objects.select_for_update().get(pk=asset_id)
                if (
                    asset.scan_status != DigitalAsset.ScanStatus.SCANNING
                    or asset.scan_started_at != claimed_at
                ):
                    continue
                asset.scan_status = final_status
                asset.scan_started_at = None
                if final_status == DigitalAsset.ScanStatus.REJECTED:
                    asset.is_active = False
                    infected += 1
                elif final_status == DigitalAsset.ScanStatus.READY:
                    clean += 1
                asset.save(update_fields=["scan_status", "scan_started_at", "is_active"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Processed {len(candidates)} scan candidates: "
                f"{clean} clean, {infected} rejected, {errors} errors."
            )
        )
