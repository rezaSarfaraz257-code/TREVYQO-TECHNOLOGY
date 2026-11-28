import hashlib
import subprocess
import tempfile
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from commerce.models import DigitalAsset


class Command(BaseCommand):
    help = "Scan private digital assets from local or object storage with ClamAV; fail closed."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1 or limit > 1000:
            raise CommandError("--limit must be between 1 and 1000.")

        binary = getattr(settings, "CLAMDSCAN_BINARY", "clamdscan")
        timeout = getattr(settings, "CLAMAV_SCAN_TIMEOUT_SECONDS", 60)
        stale_before = timezone.now() - timedelta(minutes=15)
        candidates = list(
            DigitalAsset.objects.filter(
                Q(scan_status=DigitalAsset.ScanStatus.PENDING)
                | (
                    Q(scan_status=DigitalAsset.ScanStatus.SCANNING)
                    & (Q(scan_started_at__lt=stale_before) | Q(scan_started_at__isnull=True))
                )
            ).order_by("created_at").values_list("id", flat=True)[:limit]
        )

        clean = infected = errors = integrity_errors = 0
        for asset_id in candidates:
            with transaction.atomic():
                asset = DigitalAsset.objects.select_for_update().get(pk=asset_id)
                reclaimable = (
                    asset.scan_status == DigitalAsset.ScanStatus.PENDING
                    or (
                        asset.scan_status == DigitalAsset.ScanStatus.SCANNING
                        and (
                            asset.scan_started_at is None
                            or asset.scan_started_at < stale_before
                        )
                    )
                )
                if not reclaimable or not asset.is_active:
                    continue
                claimed_at = timezone.now()
                asset.scan_status = DigitalAsset.ScanStatus.SCANNING
                asset.scan_started_at = claimed_at
                asset.save(update_fields=["scan_status", "scan_started_at"])

            final_status = DigitalAsset.ScanStatus.PENDING
            try:
                digest = hashlib.sha256()
                with asset.file.open("rb") as source, tempfile.NamedTemporaryFile(
                    mode="wb", prefix="trevyqo-clamav-", suffix=".scan"
                ) as temporary:
                    for chunk in source.chunks():
                        digest.update(chunk)
                        temporary.write(chunk)
                    temporary.flush()

                    if digest.hexdigest() != asset.sha256:
                        final_status = DigitalAsset.ScanStatus.REJECTED
                        integrity_errors += 1
                    else:
                        result = subprocess.run(
                            [binary, "--no-summary", "--fdpass", temporary.name],
                            capture_output=True,
                            text=True,
                            timeout=timeout,
                            check=False,
                        )
                        if result.returncode == 0:
                            final_status = DigitalAsset.ScanStatus.READY
                        elif result.returncode == 1:
                            final_status = DigitalAsset.ScanStatus.REJECTED
                        else:
                            errors += 1
            except Exception as exc:
                errors += 1
                self.stderr.write(
                    f"Asset {asset_id}: storage/scanner error ({type(exc).__name__}); asset remains quarantined."
                )

            with transaction.atomic():
                current = DigitalAsset.objects.select_for_update().get(pk=asset_id)
                if (
                    current.scan_status != DigitalAsset.ScanStatus.SCANNING
                    or current.scan_started_at != claimed_at
                ):
                    continue
                current.scan_status = final_status
                current.scan_started_at = None
                if final_status == DigitalAsset.ScanStatus.REJECTED:
                    current.is_active = False
                    infected += 1
                elif final_status == DigitalAsset.ScanStatus.READY:
                    clean += 1
                current.save(update_fields=["scan_status", "scan_started_at", "is_active"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Candidates {len(candidates)}; clean {clean}; rejected {infected}; "
                f"integrity failures {integrity_errors}; scanner/storage errors {errors}."
            )
        )
