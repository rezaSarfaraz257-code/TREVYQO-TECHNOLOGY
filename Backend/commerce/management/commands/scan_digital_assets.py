import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from commerce.models import DigitalAsset


class Command(BaseCommand):
    help = "Scan pending private digital assets with ClamAV; fail closed if unavailable."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1 or limit > 1000:
            raise CommandError("--limit must be between 1 and 1000.")

        binary = getattr(settings, "CLAMDSCAN_BINARY", "clamdscan")
        pending_ids = list(
            DigitalAsset.objects.filter(
                scan_status=DigitalAsset.ScanStatus.PENDING
            ).order_by("created_at").values_list("id", flat=True)[:limit]
        )
        clean = infected = errors = 0

        for asset_id in pending_ids:
            with transaction.atomic():
                asset = DigitalAsset.objects.select_for_update().get(pk=asset_id)
                if asset.scan_status != DigitalAsset.ScanStatus.PENDING:
                    continue
                try:
                    result = subprocess.run(
                        [binary, "--no-summary", "--fdpass", asset.file.path],
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
                    errors += 1
                    self.stderr.write(f"Asset {asset.id}: scanner unavailable/error ({exc}).")
                    continue

                if result.returncode == 0:
                    asset.scan_status = DigitalAsset.ScanStatus.READY
                    asset.save(update_fields=["scan_status"])
                    clean += 1
                elif result.returncode == 1:
                    asset.scan_status = DigitalAsset.ScanStatus.REJECTED
                    asset.is_active = False
                    asset.save(update_fields=["scan_status", "is_active"])
                    infected += 1
                else:
                    errors += 1
                    self.stderr.write(
                        f"Asset {asset.id}: scanner failed ({result.returncode}); left pending."
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Scanned {len(pending_ids)} pending assets: "
                f"{clean} clean, {infected} rejected, {errors} errors."
            )
        )
