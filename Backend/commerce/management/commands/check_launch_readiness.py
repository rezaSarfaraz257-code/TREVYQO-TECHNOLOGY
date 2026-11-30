import os
import secrets
import subprocess
import tempfile

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from commerce.management.refund_readiness import assess_hesabpay_refund_configuration
from commerce.models import DigitalAsset


EICAR_TEST_SIGNATURE = (
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)


def clamav_detects_eicar(binary, timeout):
    """Verify the live daemon detects the harmless industry-standard EICAR test signature."""
    sample_path = os.path.abspath(
        f".trevyqo-eicar-{secrets.token_hex(8)}.txt"
    )
    try:
        with open(sample_path, "xb") as sample:
            sample.write(EICAR_TEST_SIGNATURE)
            sample.flush()
            result = subprocess.run(
                [binary, "--no-summary", "--fdpass", sample_path],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            return result.returncode == 1
    finally:
        try:
            os.unlink(sample_path)
        except FileNotFoundError:
            pass


class Command(BaseCommand):
    help = "Run non-destructive production launch checks for PostgreSQL, private S3, ClamAV, and HesabPay configuration."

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
                        storage.delete(saved_name)
                    except Exception:
                        self.stderr.write("WARNING: temporary storage probe cleanup failed.")
        else:
            record("private_s3_round_trip", False, "Skipped because private S3 is not configured.")

        clam_daemon_ok = False
        try:
            result = subprocess.run(
                [settings.CLAMDSCAN_BINARY, "--ping=3"],
                capture_output=True,
                text=True,
                timeout=min(max(settings.CLAMAV_SCAN_TIMEOUT_SECONDS, 1), 15),
                check=False,
            )
            clam_daemon_ok = result.returncode == 0
            record(
                "clamav_daemon",
                clam_daemon_ok,
                "clamd responded to ping."
                if clam_daemon_ok
                else f"clamd ping failed with exit code {result.returncode}.",
            )
        except Exception as exc:
            record("clamav_daemon", False, f"ClamAV daemon check failed ({type(exc).__name__}).")

        if clam_daemon_ok:
            try:
                eicar_detected = clamav_detects_eicar(
                    settings.CLAMDSCAN_BINARY,
                    min(max(settings.CLAMAV_SCAN_TIMEOUT_SECONDS, 1), 30),
                )
                record(
                    "clamav_eicar_detection",
                    eicar_detected,
                    "ClamAV detected the temporary EICAR test signature."
                    if eicar_detected
                    else "ClamAV did not detect the EICAR test signature; quarantine must remain fail-closed.",
                )
            except Exception as exc:
                record("clamav_eicar_detection", False, f"EICAR scanner test failed ({type(exc).__name__}).")
        else:
            record("clamav_eicar_detection", False, "Skipped because the ClamAV daemon is unavailable.")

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

        refund_ready, refund_detail = assess_hesabpay_refund_configuration(
            environment=settings.HESABPAY_ENVIRONMENT,
            refunds_enabled=settings.HESABPAY_REFUNDS_ENABLED,
            api_key=settings.HESABPAY_API_KEY,
            merchant_account=settings.HESABPAY_MERCHANT_ACCOUNT_NUMBER,
            success_status=settings.HESABPAY_SUCCESS_TRANSACTION_STATUS,
            amount_match_mode=settings.HESABPAY_RECEIVED_AMOUNT_MATCH_MODE,
        )
        record("hesabpay_refund_configuration", refund_ready, refund_detail)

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
