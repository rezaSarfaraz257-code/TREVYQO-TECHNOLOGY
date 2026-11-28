import secrets
import subprocess

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from commerce.models import DigitalAsset


class Command(BaseCommand):
    help = "Run non-destructive production launch checks for PostgreSQL, private S3, ClamAV, and HesabPay sandbox configuration."

    def handle(self, *args, **options):
        checks = []

        def record(name, ok, detail):
            checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})
            style = self.style.SUCCESS if ok else self.style.ERROR
            self.stdout.write(style(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}"))

        try:
            connection.ensure_connection()
            is_postgres = connection.vendor == "postgresql"
            record(
                "postgresql",
                is_postgres,
                f"Connected database vendor: {connection.vendor}; production requires PostgreSQL.",
            )
        except Exception as exc:
            record("postgresql", False, f"Database connection failed ({type(exc).__name__}).")

        record(
            "private_s3_configuration",
            settings.PRIVATE_ASSET_STORAGE_BACKEND == "s3"
            and bool(settings.PRIVATE_ASSET_STORAGE_BUCKET),
            "Private S3 backend and bucket are configured."
            if settings.PRIVATE_ASSET_STORAGE_BACKEND == "s3" and settings.PRIVATE_ASSET_STORAGE_BUCKET
            else "Production requires PRIVATE_ASSET_STORAGE_BACKEND=s3 and a bucket.",
        )

        if settings.PRIVATE_ASSET_STORAGE_BACKEND == "s3" and settings.PRIVATE_ASSET_STORAGE_BUCKET:
            storage = DigitalAsset._meta.get_field("file").storage
            probe_name = f"launch-readiness-probes/{secrets.token_hex(16)}.txt"
            saved_name = None
            try:
                saved_name = storage.save(probe_name, ContentFile(b"trevyqo-storage-probe"))
                with storage.open(saved_name, "rb") as stored:
                    round_trip_ok = stored.read() == b"trevyqo-storage-probe"
                storage.delete(saved_name)
                saved_name = None
                record("private_s3_round_trip", round_trip_ok, "Temporary object write/read/delete completed.")
            except Exception as exc:
                record("private_s3_round_trip", False, f"Storage probe failed ({type(exc).__name__}).")
            finally:
                if saved_name:
                    try:
                        default_storage.delete(saved_name)
                    except Exception:
                        self.stderr.write("WARNING: temporary storage probe cleanup failed.")
        else:
            record("private_s3_round_trip", False, "Skipped because private S3 is not configured.")

        try:
            result = subprocess.run(
                [settings.CLAMDSCAN_BINARY, "--ping=3"],
                capture_output=True,
                text=True,
                timeout=min(max(settings.CLAMAV_SCAN_TIMEOUT_SECONDS, 1), 15),
                check=False,
            )
            clam_ok = result.returncode == 0
            record(
                "clamav_daemon",
                clam_ok,
                "clamd responded to ping."
                if clam_ok
                else f"clamd ping failed with exit code {result.returncode}.",
            )
        except Exception as exc:
            record("clamav_daemon", False, f"ClamAV daemon check failed ({type(exc).__name__}).")

        sandbox_ready = (
            settings.HESABPAY_ENVIRONMENT == "sandbox"
            and bool(settings.HESABPAY_API_KEY.strip())
            and bool(settings.HESABPAY_MERCHANT_ACCOUNT_NUMBER)
        )
        record(
            "hesabpay_sandbox_configuration",
            sandbox_ready,
            "Sandbox mode, server-side API key, and merchant account number are configured."
            if sandbox_ready
            else "Requires HESABPAY_ENVIRONMENT=sandbox, HESABPAY_API_KEY, and HESABPAY_MERCHANT_ACCOUNT_NUMBER.",
        )

        self.stdout.write("")
        passed = sum(item["status"] == "PASS" for item in checks)
        failed = len(checks) - passed
        self.stdout.write(f"Launch readiness checks: {passed} passed, {failed} failed.")
        self.stdout.write(
            "This command does not perform a HesabPay transaction, backup/restore drill, "
            "security review, or accounting approval."
        )
        if failed:
            raise CommandError("Production launch readiness checks failed.")
