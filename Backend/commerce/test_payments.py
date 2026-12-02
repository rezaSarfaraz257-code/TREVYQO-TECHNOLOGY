from datetime import timedelta
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from commerce.models import LedgerEntry, LedgerJournal, Order, PaymentAttempt, PaymentEvent
from commerce.payment_services import (
    PaymentConflict,
    start_hesabpay_attempt,
)
from commerce.providers.hesabpay import (
    HesabPayConfigurationError,
    HesabPayProtocolError,
    PaymentSession,
    create_payment_session,
    get_transaction_detail,
    verify_webhook_signature,
)

User = get_user_model()


class HesabPayPaymentTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.category = Category.objects.create(name="Payments", slug="payments")
        self.seller_user = User.objects.create_user(
            username="payment-seller@example.com",
            email="payment-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Payment Seller", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="payment-buyer@example.com",
            email="payment-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.order = self.create_order()
        self.client.force_authenticate(user=self.buyer)

    def create_order(self, currency="AFN"):
        listing = Listing.objects.create(
            seller=self.seller,
            category=self.category,
            title="Digital workbook",
            summary="A downloadable workbook.",
            description="A complete digital workbook.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=2500,
            currency=currency,
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        return Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            listing=listing,
            item_title=listing.title,
            item_kind=listing.kind,
            unit_price_minor_units=listing.price_minor_units,
            quantity=1,
            currency=currency,
            idempotency_key=f"initial-order-{currency}",
        )

    def session(self):
        return PaymentSession(
            session_id="00000000-0000-4000-8000-000000000001",
            checkout_url="https://checkout.hesab.com/session/example",
            expires_at=timezone.now() + timedelta(minutes=15),
        )

    def create_attempt(self, key="payment-attempt-01"):
        return PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.PENDING,
            idempotency_key=key,
            amount_minor_units=self.order.total_minor_units,
            currency=self.order.currency,
            provider_session_id=self.session().session_id,
            checkout_url=self.session().checkout_url,
            expires_at=self.session().expires_at,
        )

    def success_payload(self, attempt, transaction_id="txn-hesab-001", amount="25.00"):
        return {
            "success": True,
            "status_code": 10,
            "transaction_id": transaction_id,
            "user_id": str(attempt.id),
            "session_id": attempt.provider_session_id,
            "amount": amount,
            "signature": "verified-signature",
            "timestamp": "1764350000",
        }

    @patch("commerce.payment_services.create_payment_session")
    def test_checkout_creates_provider_session_and_is_idempotent(self, create_session):
        create_session.return_value = self.session()
        with self.settings(HESABPAY_API_KEY="sandbox-key", HESABPAY_ENVIRONMENT="sandbox"):
            first = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="pay-session-0001",
            )
            second = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="pay-session-0001",
            )
            conflict = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="pay-session-0002",
            )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["status"], PaymentAttempt.Status.PENDING)
        self.assertEqual(first.data["amount_minor_units"], 2500)
        self.assertEqual(first.data["currency"], "AFN")
        self.assertEqual(first.data["checkout_url"], self.session().checkout_url)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(create_session.call_count, 1)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_fast_verified_webhook_is_not_downgraded_by_late_checkout_response(self):
        def create_session_then_deliver_webhook(attempt, order):
            session = self.session()
            callback = {
                "success": True,
                "status_code": 10,
                "transaction_id": "txn-webhook-before-checkout-response",
                "user_id": str(attempt.id),
                "session_id": session.session_id,
                "amount": "25.00",
                "signature": "verified-signature",
                "timestamp": "1764350000",
            }
            webhook_response = self.client.post(
                "/api/v1/webhooks/hesabpay/", callback, format="json"
            )
            self.assertEqual(webhook_response.status_code, 200)
            return session

        with (
            patch(
                "commerce.payment_services.create_payment_session",
                side_effect=create_session_then_deliver_webhook,
            ),
            patch("commerce.payment_services.verify_webhook_signature", return_value=True),
            self.settings(HESABPAY_API_KEY="sandbox-key", HESABPAY_ENVIRONMENT="sandbox"),
        ):
            response = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="fast-webhook-race-01",
            )

        self.assertEqual(response.status_code, 201)
        self.order.refresh_from_db()
        attempt = PaymentAttempt.objects.get(order=self.order)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(
            attempt.provider_transaction_id,
            "txn-webhook-before-checkout-response",
        )
        self.assertEqual(attempt.provider_session_id, self.session().session_id)
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 1)
        self.assertEqual(PaymentEvent.objects.filter(attempt=attempt).count(), 1)

    def test_provider_error_does_not_downgrade_verified_webhook_success(self):
        from commerce.providers.hesabpay import HesabPayUnavailable

        def deliver_webhook_then_lose_checkout_response(attempt, order):
            callback = {
                "success": True,
                "status_code": 10,
                "transaction_id": "txn-webhook-before-provider-timeout",
                "user_id": str(attempt.id),
                "session_id": self.session().session_id,
                "amount": "25.00",
                "signature": "verified-signature",
                "timestamp": "1764350000",
            }
            webhook_response = self.client.post(
                "/api/v1/webhooks/hesabpay/", callback, format="json"
            )
            self.assertEqual(webhook_response.status_code, 200)
            raise HesabPayUnavailable("provider response timed out after webhook delivery")

        with (
            patch(
                "commerce.payment_services.create_payment_session",
                side_effect=deliver_webhook_then_lose_checkout_response,
            ),
            patch("commerce.payment_services.verify_webhook_signature", return_value=True),
            self.settings(HESABPAY_API_KEY="sandbox-key", HESABPAY_ENVIRONMENT="sandbox"),
        ):
            response = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="webhook-before-timeout-01",
            )

        self.assertEqual(response.status_code, 503)
        self.order.refresh_from_db()
        attempt = PaymentAttempt.objects.get(order=self.order)
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(
            attempt.provider_transaction_id,
            "txn-webhook-before-provider-timeout",
        )
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 1)
        self.assertEqual(PaymentEvent.objects.filter(attempt=attempt).count(), 1)

    def test_checkout_requires_merchant_credentials(self):
        with self.settings(HESABPAY_API_KEY=""):
            response = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="missing-key-001",
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    @patch("commerce.payment_services.create_payment_session")
    def test_checkout_rejects_non_afn_orders(self, create_session):
        usd_order = self.create_order(currency="USD")
        with self.settings(HESABPAY_API_KEY="sandbox-key"):
            response = self.client.post(
                f"/api/v1/orders/{usd_order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="usd-payment-001",
            )
        self.assertEqual(response.status_code, 409)
        create_session.assert_not_called()

    @patch("commerce.payment_services.create_payment_session")
    def test_unknown_provider_outcome_blocks_automatic_retry(self, create_session):
        from commerce.providers.hesabpay import HesabPayUnavailable

        create_session.side_effect = HesabPayUnavailable("timeout")
        with self.settings(HESABPAY_API_KEY="sandbox-key"):
            response = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="unknown-payment-01",
            )
            retry = self.client.post(
                f"/api/v1/orders/{self.order.id}/payments/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="unknown-payment-02",
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(retry.status_code, 409)
        self.assertEqual(
            PaymentAttempt.objects.get().status, PaymentAttempt.Status.UNKNOWN
        )

    def test_only_order_buyer_can_view_or_start_payment(self):
        self.client.force_authenticate(user=self.seller_user)
        response = self.client.post(
            f"/api/v1/orders/{self.order.id}/payments/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY="seller-pay-0001",
        )
        self.assertEqual(response.status_code, 404)

    @patch("commerce.providers.hesabpay.httpx.request")
    def test_provider_session_request_uses_server_key_and_minor_unit_snapshot(self, request):
        request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "success": True,
                "session_id": self.session().session_id,
                "url": self.session().checkout_url,
                "expires_at": self.session().expires_at.isoformat(),
            },
        )
        attempt = PaymentAttempt(
            idempotency_key="provider-session-01",
            order=self.order,
            amount_minor_units=2500,
            currency="AFN",
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
            HESABPAY_ENVIRONMENT="sandbox",
        ):
            result = create_payment_session(attempt, self.order)

        self.assertEqual(result.session_id, self.session().session_id)
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://api-sandbox.hesab.com/api/v1/payment/create-session")
        self.assertEqual(kwargs["headers"]["Authorization"], "API-KEY server-only-key")
        self.assertEqual(kwargs["json"]["user_id"], str(attempt.id))
        self.assertEqual(kwargs["json"]["items"][0]["price"], 25)

    @patch("commerce.providers.hesabpay.httpx.request")
    def test_provider_rejects_untrusted_checkout_redirect(self, request):
        request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "success": True,
                "session_id": self.session().session_id,
                "url": "https://evil.example/checkout",
                "expires_at": self.session().expires_at.isoformat(),
            },
        )
        attempt = PaymentAttempt(
            idempotency_key="provider-session-02",
            order=self.order,
            amount_minor_units=2500,
            currency="AFN",
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
            HESABPAY_ENVIRONMENT="sandbox",
        ):
            with self.assertRaises(HesabPayProtocolError):
                create_payment_session(attempt, self.order)

    def test_provider_api_key_is_never_sent_to_untrusted_or_insecure_hosts(self):
        for endpoint in (
            "http://api-sandbox.hesab.com",
            "https://hesab.com.attacker.example",
            "https://api-sandbox.hesab.com:8443",
            "https://user:pass@api-sandbox.hesab.com",
        ):
            with self.subTest(endpoint=endpoint):
                with self.settings(
                    HESABPAY_API_KEY="server-only-key",
                    HESABPAY_API_URL=endpoint,
                ):
                    with self.assertRaises(HesabPayConfigurationError):
                        verify_webhook_signature("signed", "1764350000")

    @patch("commerce.providers.hesabpay.httpx.request")
    def test_signature_verification_calls_provider_verification_endpoint(self, request):
        request.return_value = SimpleNamespace(
            status_code=200, json=lambda: {"success": True}
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
        ):
            verified = verify_webhook_signature("sig", "1764350000")
        self.assertTrue(verified)
        args, kwargs = request.call_args
        self.assertEqual(args[1], "https://api-sandbox.hesab.com/api/v1/hesab/webhooks/verify-signature")
        self.assertEqual(kwargs["json"], {"signature": "sig", "timestamp": "1764350000"})
        self.assertIs(kwargs["follow_redirects"], False)

    @patch("commerce.providers.hesabpay.httpx.request")
    def test_signature_verification_rejects_redirect_even_with_success_json(self, request):
        request.return_value = SimpleNamespace(
            status_code=302, json=lambda: {"success": True}
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
        ):
            with self.assertRaises(HesabPayProtocolError):
                verify_webhook_signature("sig", "1764350000")
        self.assertIs(request.call_args.kwargs["follow_redirects"], False)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_signed_validation_challenge_never_changes_an_order(self, verify):
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {
                "type": "webhook.validation",
                "test": True,
                "validation_id": "challenge-uuid",
                "signature": "signed",
                "timestamp": "1764350000",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["validation"], True)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        verify.assert_called_once()

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_verified_payment_success_marks_order_paid_and_is_idempotent(self, verify):
        attempt = self.create_attempt()
        payload = self.success_payload(attempt)
        first = self.client.post("/api/v1/webhooks/hesabpay/", payload, format="json")
        second = self.client.post("/api/v1/webhooks/hesabpay/", payload, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(attempt.provider_transaction_id, "txn-hesab-001")
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 1)
        self.assertEqual(LedgerEntry.objects.filter(journal__order=self.order).count(), 2)
        self.assertEqual(verify.call_count, 2)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_second_success_transaction_preserves_settled_attempt_and_ledger_identity(self, verify):
        attempt = self.create_attempt()
        first = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt, transaction_id="txn-original-settlement"),
            format="json",
        )
        second = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt, transaction_id="txn-additional-payment"),
            format="json",
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        journal = LedgerJournal.objects.get(order=self.order)
        self.assertEqual(PaymentEvent.objects.count(), 2)
        additional_event = PaymentEvent.objects.get(
            transaction_id="txn-additional-payment"
        )

        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(attempt.provider_transaction_id, "txn-original-settlement")
        self.assertEqual(journal.provider_transaction_id, "txn-original-settlement")
        self.assertEqual(
            additional_event.processing_result,
            PaymentEvent.ProcessingResult.REVIEW_REQUIRED,
        )

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_success_with_existing_transaction_on_pending_attempt_requires_review(self, verify):
        attempt = self.create_attempt()
        attempt.provider_transaction_id = "txn-preexisting-unreconciled"
        attempt.save(update_fields=["provider_transaction_id"])

        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt, transaction_id="txn-new-success"),
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        event = PaymentEvent.objects.get(transaction_id="txn-new-success")
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW_REQUIRED)
        self.assertEqual(
            attempt.provider_transaction_id, "txn-preexisting-unreconciled"
        )
        self.assertEqual(
            attempt.failure_code, "existing_transaction_requires_reconciliation"
        )
        self.assertEqual(event.processing_result, PaymentEvent.ProcessingResult.REVIEW_REQUIRED)
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_success_webhook_ignores_failure_stage_and_duplicate_remains_idempotent(self, verify):
        attempt = self.create_attempt()
        payload = {
            **self.success_payload(attempt),
            "failure_stage": "provider_noise_not_applicable_to_success",
        }
        first = self.client.post("/api/v1/webhooks/hesabpay/", payload, format="json")
        second = self.client.post("/api/v1/webhooks/hesabpay/", payload, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["duplicate"])
        event = PaymentEvent.objects.get(attempt=attempt)
        self.assertEqual(event.event_type, "payment_success")
        self.assertEqual(event.failure_stage, "")
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 1)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_ledger_posting_failure_rolls_back_paid_transition_and_returns_retryable_error(self, verify):
        attempt = self.create_attempt()
        with self.settings(TREVYQO_PLATFORM_FEE_BPS=10000):
            response = self.client.post(
                "/api/v1/webhooks/hesabpay/",
                self.success_payload(attempt),
                format="json",
            )

        self.assertEqual(response.status_code, 503)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        self.assertEqual(LedgerJournal.objects.count(), 0)
        self.assertEqual(LedgerEntry.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_ledger_integrity_error_is_retryable_not_acknowledged_as_duplicate(self, verify):
        attempt = self.create_attempt()
        with patch(
            "commerce.payment_services.post_hesabpay_order_payment",
            side_effect=IntegrityError("ledger unique constraint"),
        ):
            response = self.client.post(
                "/api/v1/webhooks/hesabpay/",
                self.success_payload(attempt),
                format="json",
            )

        self.assertEqual(response.status_code, 503)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        self.assertEqual(LedgerJournal.objects.count(), 0)
        self.assertEqual(LedgerEntry.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=False)
    def test_invalid_signature_never_marks_order_paid(self, verify):
        attempt = self.create_attempt()
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt),
            format="json",
        )
        self.assertEqual(response.status_code, 401)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(PaymentEvent.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_amount_mismatch_never_marks_order_paid(self, verify):
        attempt = self.create_attempt()
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt, amount="24.99"),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(PaymentEvent.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_fractional_provider_success_status_code_is_rejected(self, verify):
        attempt = self.create_attempt()
        payload = {**self.success_payload(attempt), "status_code": 10.9}
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/", payload, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        self.assertEqual(LedgerJournal.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_same_provider_transaction_reference_cannot_acknowledge_conflicting_event_type(
        self, verify
    ):
        attempt = self.create_attempt()
        success = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt),
            format="json",
        )
        conflicting_failure = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {
                "success": False,
                "user_id": str(attempt.id),
                "transaction_id": "txn-hesab-001",
                "session_id": attempt.provider_session_id,
                "reason": "conflicting_provider_event",
                "signature": "verified-signature-again",
                "timestamp": "1764350001",
            },
            format="json",
        )

        self.assertEqual(success.status_code, 200)
        self.assertEqual(conflicting_failure.status_code, 400)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(LedgerJournal.objects.filter(order=self.order).count(), 1)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_payment_event_is_immutable_audit_record(self, verify):
        attempt = self.create_attempt()
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt),
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        event = PaymentEvent.objects.get(attempt=attempt)

        event.event_type = "payment_failure"
        with self.assertRaises(ValidationError):
            event.save()

        with self.assertRaises(ValidationError):
            event.delete()

        self.assertEqual(PaymentEvent.objects.get(pk=event.pk).event_type, "payment_success")

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_duplicate_transaction_cannot_enrich_missing_amount(self, verify):
        attempt = self.create_attempt()
        first_payload = {
            "success": False,
            "user_id": str(attempt.id),
            "transaction_id": "txn-hesab-no-amount",
            "session_id": attempt.provider_session_id,
            "reason": "provider_declined",
            "signature": "verified-signature",
            "timestamp": "1764350001",
        }
        first = self.client.post(
            "/api/v1/webhooks/hesabpay/", first_payload, format="json"
        )
        conflicting = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {**first_payload, "amount": "25.00", "timestamp": "1764350002"},
            format="json",
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(conflicting.status_code, 400)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        event = PaymentEvent.objects.get(transaction_id="txn-hesab-no-amount")
        self.assertIsNone(event.amount_minor_units)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_duplicate_transaction_cannot_change_failure_stage(self, verify):
        attempt = self.create_attempt()
        merchant_transfer = {
            "success": False,
            "user_id": str(attempt.id),
            "transaction_id": "txn-hesab-001",
            "session_id": attempt.provider_session_id,
            "failure_stage": "merchant_transfer",
            "reason": "awaiting_merchant_transfer",
            "signature": "verified-signature",
            "timestamp": "1764350001",
        }
        first = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            merchant_transfer,
            format="json",
        )
        conflicting = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {
                **merchant_transfer,
                "failure_stage": "customer_payment",
                "timestamp": "1764350002",
            },
            format="json",
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(conflicting.status_code, 400)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW_REQUIRED)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(LedgerJournal.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_integrity_race_rejects_conflicting_duplicate_webhook_event(self, verify):
        attempt = self.create_attempt()
        duplicate = SimpleNamespace(
            attempt_id=attempt.id,
            event_type="payment_success",
            amount_minor_units=2500,
            session_id=attempt.provider_session_id,
            failure_stage="",
        )
        no_duplicate = SimpleNamespace(first=lambda: None)
        conflicting_duplicate = SimpleNamespace(first=lambda: duplicate)

        with (
            patch.object(
                PaymentEvent.objects,
                "filter",
                side_effect=[no_duplicate, conflicting_duplicate],
            ),
            patch.object(
                PaymentEvent.objects,
                "create",
                side_effect=IntegrityError("simulated concurrent unique-key collision"),
            ),
        ):
            response = self.client.post(
                "/api/v1/webhooks/hesabpay/",
                {
                    "success": False,
                    "user_id": str(attempt.id),
                    "transaction_id": "txn-hesab-001",
                    "session_id": attempt.provider_session_id,
                    "reason": "conflicting_provider_event",
                    "signature": "verified-signature",
                    "timestamp": "1764350001",
                },
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        self.assertEqual(PaymentEvent.objects.count(), 0)
        self.assertEqual(LedgerJournal.objects.count(), 0)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_payment_failure_does_not_downgrade_verified_paid_order(self, verify):
        attempt = self.create_attempt()
        success = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt),
            format="json",
        )
        failure = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {
                "success": False,
                "user_id": str(attempt.id),
                "session_id": attempt.provider_session_id,
                "reason": "late_failure",
                "signature": "signed-again",
                "timestamp": "1764350001",
            },
            format="json",
        )
        self.assertEqual(success.status_code, 200)
        self.assertEqual(failure.status_code, 200)
        self.order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(PaymentEvent.objects.count(), 2)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_ambiguous_merchant_transfer_failure_requires_reconciliation(self, verify):
        attempt = self.create_attempt()
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            {
                "success": False,
                "user_id": str(attempt.id),
                "session_id": attempt.provider_session_id,
                "reason": "payment_declined",
                "failure_stage": "merchant_transfer",
                "payment_method": "international_card",
                "amount": "25.00",
                "signature": "signed",
                "timestamp": "1764350000",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW_REQUIRED)
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_payment_history_is_private_to_order_buyer(self, verify):
        attempt = self.create_attempt()
        self.client.force_authenticate(user=self.buyer)
        visible = self.client.get(f"/api/v1/orders/{self.order.id}/payments/")
        self.assertEqual(visible.status_code, 200)
        self.assertEqual(len(visible.data), 1)

        self.client.force_authenticate(user=self.seller_user)
        denied = self.client.get(f"/api/v1/orders/{self.order.id}/payments/")
        self.assertEqual(denied.status_code, 404)


    def test_order_cannot_be_cancelled_during_active_checkout_but_can_after_expiry(self):
        attempt = self.create_attempt()
        blocked = self.client.post(f"/api/v1/orders/{self.order.id}/cancel/")
        self.assertEqual(blocked.status_code, 409)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

        attempt.expires_at = timezone.now() - timedelta(seconds=1)
        attempt.save(update_fields=["expires_at"])
        cancelled = self.client.post(f"/api/v1/orders/{self.order.id}/cancel/")
        self.assertEqual(cancelled.status_code, 200)
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.EXPIRED)
        self.assertEqual(self.order.status, Order.Status.CANCELLED)


    @patch("commerce.providers.hesabpay.httpx.request")
    def test_transaction_lookup_uses_encoded_id_and_server_side_api_key(self, request):
        request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "success": True,
                "data": {
                    "hesab_transaction_id": "txn/with space",
                    "to_account_number": "merchant-123",
                    "amount": 25,
                    "status": 1,
                },
            },
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
        ):
            details = get_transaction_detail("txn/with space")

        self.assertEqual(details["hesab_transaction_id"], "txn/with space")
        args, kwargs = request.call_args
        self.assertEqual(
            args[1],
            "https://api-sandbox.hesab.com/api/v1/hesab/get/transaction-detail/txn%2Fwith%20space",
        )
        self.assertEqual(kwargs["headers"]["Authorization"], "API-KEY server-only-key")
        self.assertIsNone(kwargs["json"])

    @patch("commerce.providers.hesabpay.httpx.request")
    def test_transaction_lookup_rejects_mismatched_provider_transaction_id(self, request):
        request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "success": True,
                "data": {
                    "hesab_transaction_id": "different-transaction",
                    "to_account_number": "merchant-123",
                    "amount": 25,
                    "status": 1,
                },
            },
        )
        with self.settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_API_URL="https://api-sandbox.hesab.com",
        ):
            with self.assertRaises(HesabPayProtocolError):
                get_transaction_detail("requested-transaction")


    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    @patch("commerce.payment_services.verify_webhook_signature", return_value=True)
    def test_database_rejects_direct_payment_event_mutation(self, verify):
        attempt = self.create_attempt()
        response = self.client.post(
            "/api/v1/webhooks/hesabpay/",
            self.success_payload(attempt),
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        event = PaymentEvent.objects.get(attempt=attempt)

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_paymentevent SET event_type = %s WHERE id = %s",
                        ["payment_failure", str(event.pk)],
                    )
        event.refresh_from_db()
        self.assertEqual(event.event_type, "payment_success")

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_direct_payment_attempt_snapshot_mutation(self):
        attempt = self.create_attempt()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_paymentattempt SET amount_minor_units = %s WHERE id = %s",
                        [2600, str(attempt.pk)],
                    )
        attempt.refresh_from_db()
        self.assertEqual(attempt.amount_minor_units, 2500)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_allows_first_provider_reference_then_rejects_replacement(self):
        attempt = self.create_attempt()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE commerce_paymentattempt SET provider_transaction_id = %s WHERE id = %s",
                ["verified-provider-txn-001", str(attempt.pk)],
            )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_paymentattempt SET provider_transaction_id = %s WHERE id = %s",
                        ["attacker-replacement-txn", str(attempt.pk)],
                    )
        attempt.refresh_from_db()
        self.assertEqual(attempt.provider_transaction_id, "verified-provider-txn-001")


    def test_financial_snapshot_fields_cannot_be_changed_after_creation(self):
        attempt = self.create_attempt()
        for field, value in (
            ("amount_minor_units", 2600),
            ("currency", "USD"),
            ("provider", "another-provider"),
            ("idempotency_key", "changed-payment-key"),
        ):
            with self.subTest(field=field):
                setattr(attempt, field, value)
                with self.assertRaises(ValidationError):
                    attempt.save(update_fields=[field])
                attempt.refresh_from_db()

    def test_payment_attempt_order_snapshot_cannot_be_changed_via_foreign_key_update_field(self):
        attempt = self.create_attempt()
        replacement_order = self.create_order(currency="USD")

        attempt.order = replacement_order
        with self.assertRaises(ValidationError):
            attempt.save(update_fields=["order"])

        attempt.refresh_from_db()
        self.assertEqual(attempt.order_id, self.order.id)

    def test_provider_references_can_be_set_once_but_not_replaced_or_cleared(self):
        attempt = self.create_attempt()
        attempt.provider_transaction_id = "verified-provider-txn-001"
        attempt.save(update_fields=["provider_transaction_id"])
        attempt.refresh_from_db()

        attempt.provider_transaction_id = "different-provider-txn-002"
        with self.assertRaises(ValidationError):
            attempt.save(update_fields=["provider_transaction_id"])
        attempt.refresh_from_db()

        attempt.provider_transaction_id = ""
        with self.assertRaises(ValidationError):
            attempt.save(update_fields=["provider_transaction_id"])

    def test_provider_session_references_are_write_once_and_expiry_remains_mutable(self):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.PENDING,
            idempotency_key="write-once-provider-refs",
            amount_minor_units=self.order.total_minor_units,
            currency=self.order.currency,
        )
        attempt.provider_session_id = "session-verified-001"
        attempt.checkout_url = "https://checkout.hesab.com/pay/session-verified-001"
        attempt.expires_at = timezone.now() + timedelta(minutes=15)
        attempt.save(update_fields=["provider_session_id", "checkout_url", "expires_at"])
        attempt.refresh_from_db()

        for field, value in (
            ("provider_session_id", "session-attacker-002"),
            ("checkout_url", "https://checkout.hesab.com/pay/attacker"),
        ):
            with self.subTest(field=field):
                setattr(attempt, field, value)
                with self.assertRaises(ValidationError):
                    attempt.save(update_fields=[field])
                attempt.refresh_from_db()

        # Expiry is lifecycle metadata: provider/session expiry handling may
        # legitimately shorten it or mark the session expired.
        attempt.expires_at = timezone.now() - timedelta(seconds=1)
        attempt.save(update_fields=["expires_at"])
        attempt.refresh_from_db()
        self.assertLess(attempt.expires_at, timezone.now())

    def test_database_rejects_invalid_payment_event_enums(self):
        attempt = self.create_attempt()
        base = {
            "attempt": attempt,
            "provider": PaymentAttempt.Provider.HESABPAY,
            "merchant_reference": str(attempt.id),
            "payload_sha256": "a" * 64,
            "signature_verified": True,
        }
        for values in (
            {"event_type": "payment_refunded", "processing_result": "accepted"},
            {"event_type": "payment_success", "processing_result": "silently_paid"},
        ):
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        PaymentEvent.objects.create(**base, **values)

