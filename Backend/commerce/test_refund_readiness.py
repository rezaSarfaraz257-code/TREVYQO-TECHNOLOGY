from django.test import SimpleTestCase

from commerce.management.refund_readiness import assess_hesabpay_refund_configuration


class HesabPayRefundReadinessTests(SimpleTestCase):
    def assess(self, **overrides):
        values = {
            "environment": "sandbox",
            "refunds_enabled": True,
            "api_key": "sandbox-api-key",
            "merchant_account": "merchant-001",
            "success_status": "10",
            "amount_match_mode": "checkout_total",
        }
        values.update(overrides)
        return assess_hesabpay_refund_configuration(**values)

    def test_complete_sandbox_refund_configuration_passes(self):
        ok, detail = self.assess()
        self.assertTrue(ok)
        self.assertIn("checkout-total", detail)

    def test_disabled_refunds_pass_without_credentials(self):
        ok, detail = self.assess(
            refunds_enabled=False,
            api_key="",
            merchant_account="",
            success_status="",
            amount_match_mode="",
        )
        self.assertTrue(ok)
        self.assertIn("intentionally disabled", detail)

    def test_enabled_refunds_fail_without_api_key(self):
        ok, _ = self.assess(api_key="")
        self.assertFalse(ok)

    def test_enabled_refunds_fail_without_merchant_account(self):
        ok, _ = self.assess(merchant_account="")
        self.assertFalse(ok)

    def test_enabled_refunds_fail_without_exact_numeric_success_status(self):
        for value in ("", "success", "10.0", None):
            with self.subTest(value=value):
                ok, _ = self.assess(success_status=value)
                self.assertFalse(ok)

    def test_enabled_refunds_fail_for_unsafe_amount_matching_mode(self):
        ok, _ = self.assess(amount_match_mode="provider_amount")
        self.assertFalse(ok)

    def test_enabled_refunds_fail_outside_sandbox(self):
        ok, _ = self.assess(environment="production")
        self.assertFalse(ok)
