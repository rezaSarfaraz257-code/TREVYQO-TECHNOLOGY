from django.test import SimpleTestCase, override_settings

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
