from django.test import SimpleTestCase

from commerce.providers.hesabpay import HesabPayProtocolError, _validated_checkout_url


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
