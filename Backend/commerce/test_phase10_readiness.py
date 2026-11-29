from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from commerce.management.commands.check_launch_readiness import (
    EICAR_TEST_SIGNATURE,
    clamav_detects_eicar,
)
from commerce.payment_services import PaymentConfiguration, _ensure_live_payments_allowed


class Phase10LaunchGateTests(SimpleTestCase):
    @override_settings(
        HESABPAY_ENVIRONMENT="production",
        HESABPAY_LIVE_PAYMENTS_ENABLED=False,
    )
    def test_live_payments_are_disabled_by_default(self):
        with self.assertRaises(PaymentConfiguration):
            _ensure_live_payments_allowed()

    @override_settings(
        HESABPAY_ENVIRONMENT="production",
        HESABPAY_LIVE_PAYMENTS_ENABLED=True,
    )
    def test_live_payments_require_explicit_launch_flag(self):
        _ensure_live_payments_allowed()

    @override_settings(
        HESABPAY_ENVIRONMENT="sandbox",
        HESABPAY_LIVE_PAYMENTS_ENABLED=False,
    )
    def test_sandbox_is_not_blocked_by_live_payment_gate(self):
        _ensure_live_payments_allowed()


class ClamAVEicarReadinessTests(SimpleTestCase):
    @patch("commerce.management.commands.check_launch_readiness.subprocess.run")
    def test_eicar_signature_is_passed_to_scanner_and_detection_is_required(self, run):
        def detect(args, **kwargs):
            with open(args[-1], "rb") as sample:
                self.assertEqual(sample.read(), EICAR_TEST_SIGNATURE)
            self.assertEqual(args[1:3], ["--no-summary", "--fdpass"])
            self.assertTrue(kwargs["check"] is False)
            return SimpleNamespace(returncode=1)

        run.side_effect = detect
        self.assertTrue(clamav_detects_eicar("clamdscan", 5))
        run.assert_called_once()

    @patch("commerce.management.commands.check_launch_readiness.subprocess.run")
    def test_clean_result_does_not_count_as_eicar_detection(self, run):
        run.return_value = SimpleNamespace(returncode=0)
        self.assertFalse(clamav_detects_eicar("clamdscan", 5))

    @patch("commerce.management.commands.check_launch_readiness.subprocess.run")
    def test_scanner_error_does_not_count_as_eicar_detection(self, run):
        run.return_value = SimpleNamespace(returncode=2)
        self.assertFalse(clamav_detects_eicar("clamdscan", 5))
