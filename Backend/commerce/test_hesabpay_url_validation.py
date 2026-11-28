from django.test import SimpleTestCase, override_settings

from commerce.providers.hesabpay import (
    HesabPayConfigurationError,
    HesabPayProtocolError,
    _validated_api_base_url,
    _validated_checkout_url,
)


class HesabPayCheckoutUrlValidationTests(SimpleTestCase):
    def test_accepts_https_checkout_url_on_default_port(self):
        url = "https://checkout.hesab.com/session/opaque-token?signature=abc"
        self.assertEqual(_validated_checkout_url(url), url)

    def test_rejects_non_https_or_untrusted_checkout_hosts(self):
        for url in (
            "http://checkout.hesab.com/session/token",
            "https://hesab.com.attacker.example/session/token",
            "https://checkout.hesab.com:8443/session/token",
            "https://user:pass@checkout.hesab.com/session/token",
            "https://checkout.hesab.com/session/token#untrusted-fragment",
        ):
            with self.subTest(url=url):
                with self.assertRaises(HesabPayProtocolError):
                    _validated_checkout_url(url)

    def test_malformed_authority_is_reported_as_provider_protocol_error(self):
        with self.assertRaises(HesabPayProtocolError):
            _validated_checkout_url("https://[::1/session/token")


class HesabPayApiOriginValidationTests(SimpleTestCase):
    @override_settings(HESABPAY_API_URL="https://api-sandbox.hesab.com")
    def test_accepts_exact_sandbox_api_origin(self):
        self.assertEqual(_validated_api_base_url(), "https://api-sandbox.hesab.com")

    @override_settings(HESABPAY_API_URL="https://api.hesab.com")
    def test_accepts_exact_production_api_origin(self):
        self.assertEqual(_validated_api_base_url(), "https://api.hesab.com")

    def test_rejects_unapproved_hosts_before_credentials_can_be_sent(self):
        for endpoint in (
            "https://attacker.example",
            "https://evil.hesab.com",
            "https://api-sandbox.hesab.com.attacker.example",
            "https://hesab.com",
            "http://api-sandbox.hesab.com",
            "https://user:pass@api-sandbox.hesab.com",
            "https://api-sandbox.hesab.com:8443",
            "https://api-sandbox.hesab.com/path",
            "https://api-sandbox.hesab.com/?override=1",
            "https://api-sandbox.hesab.com/#fragment",
        ):
            with self.subTest(endpoint=endpoint):
                with override_settings(HESABPAY_API_URL=endpoint):
                    with self.assertRaises(HesabPayConfigurationError):
                        _validated_api_base_url()

    def test_malformed_api_authority_fails_closed(self):
        with override_settings(HESABPAY_API_URL="https://[::1"):
            with self.assertRaises(HesabPayConfigurationError):
                _validated_api_base_url()
