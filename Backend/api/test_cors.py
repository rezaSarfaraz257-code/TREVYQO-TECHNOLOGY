from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from corsheaders.defaults import default_headers


ALLOWED_ORIGIN = "https://app.trevyqo.example"
DISALLOWED_ORIGIN = "https://untrusted.example"
PREFLIGHT_HEADERS = "authorization, content-type, idempotency-key"
ORDER_ID = "b4b4c12e-27d4-4a93-a5b8-5b2b3d1b89d7"


@override_settings(CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN])
class IdempotencyKeyCorsPreflightTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.paths = (
            "/api/v1/orders/",
            f"/api/v1/orders/{ORDER_ID}/payments/",
            f"/api/v1/orders/{ORDER_ID}/refunds/",
        )

    def preflight(self, path, origin):
        return self.client.options(
            path,
            HTTP_ORIGIN=origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS=PREFLIGHT_HEADERS,
        )

    def test_default_allowed_headers_are_preserved(self):
        from django.conf import settings

        self.assertTrue(set(default_headers).issubset(set(settings.CORS_ALLOW_HEADERS)))
        self.assertIn("idempotency-key", settings.CORS_ALLOW_HEADERS)

    def test_allowed_origin_can_preflight_all_commerce_writes(self):
        for path in self.paths:
            with self.subTest(path=path):
                response = self.preflight(path, ALLOWED_ORIGIN)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.headers.get("Access-Control-Allow-Origin"),
                    ALLOWED_ORIGIN,
                )
                allowed_headers = {
                    item.strip().lower()
                    for item in response.headers.get("Access-Control-Allow-Headers", "").split(",")
                }
                self.assertTrue(
                    {"authorization", "content-type", "idempotency-key"}.issubset(allowed_headers)
                )
                self.assertIn(
                    "POST",
                    response.headers.get("Access-Control-Allow-Methods", "").upper(),
                )

    def test_disallowed_origin_never_receives_cors_permission(self):
        for path in self.paths:
            with self.subTest(path=path):
                response = self.preflight(path, DISALLOWED_ORIGIN)
                self.assertNotEqual(
                    response.headers.get("Access-Control-Allow-Origin"),
                    DISALLOWED_ORIGIN,
                )
