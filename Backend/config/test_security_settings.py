from django.test import SimpleTestCase

from config.settings import parse_allowed_hosts, validate_production_security_settings


class ProductionSecurityConfigurationTests(SimpleTestCase):
    def test_missing_allowed_hosts_has_safe_development_default_only(self):
        self.assertEqual(parse_allowed_hosts(None, debug=True), ["localhost", "127.0.0.1"])
        self.assertEqual(parse_allowed_hosts(None, debug=False), [])

    def test_allowed_hosts_are_trimmed_and_empty_entries_removed(self):
        self.assertEqual(
            parse_allowed_hosts(" api.example.com, , www.example.com ", debug=False),
            ["api.example.com", "www.example.com"],
        )

    def test_production_rejects_empty_allowed_hosts(self):
        with self.assertRaisesRegex(RuntimeError, "explicit hostnames"):
            validate_production_security_settings(
                debug=False,
                allowed_hosts=[],
                ssl_redirect=True,
                hsts_seconds=31536000,
            )

    def test_production_rejects_wildcard_allowed_hosts(self):
        with self.assertRaisesRegex(RuntimeError, "wildcard/empty"):
            validate_production_security_settings(
                debug=False,
                allowed_hosts=["*"],
                ssl_redirect=True,
                hsts_seconds=31536000,
            )

    def test_production_requires_ssl_redirect(self):
        with self.assertRaisesRegex(RuntimeError, "SSL_REDIRECT"):
            validate_production_security_settings(
                debug=False,
                allowed_hosts=["api.example.com"],
                ssl_redirect=False,
                hsts_seconds=31536000,
            )

    def test_production_requires_positive_hsts_duration(self):
        for duration in (0, -1):
            with self.subTest(duration=duration):
                with self.assertRaisesRegex(RuntimeError, "HSTS_SECONDS"):
                    validate_production_security_settings(
                        debug=False,
                        allowed_hosts=["api.example.com"],
                        ssl_redirect=True,
                        hsts_seconds=duration,
                    )

    def test_development_is_not_forced_to_use_production_transport_guards(self):
        validate_production_security_settings(
            debug=True,
            allowed_hosts=["localhost"],
            ssl_redirect=False,
            hsts_seconds=0,
        )
