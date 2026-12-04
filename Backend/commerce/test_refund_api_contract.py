from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from .models import Order, PaymentAttempt, RefundExecution, RefundRequest

User = get_user_model()


class RefundStatusApiContractTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.buyer = User.objects.create_user(
            username="refund-buyer@example.com",
            email="refund-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.other_buyer = User.objects.create_user(
            username="other-buyer@example.com",
            email="other-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        seller_user = User.objects.create_user(
            username="refund-seller@example.com",
            email="refund-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        seller = SellerProfile.objects.create(
            user=seller_user, display_name="Refund Seller", is_approved=True
        )
        category = Category.objects.create(name="Refunds", slug="refunds")
        listing = Listing.objects.create(
            seller=seller,
            category=category,
            title="Refundable item",
            summary="A test listing.",
            description="A test listing for refund API contract coverage.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=2500,
            currency="AFN",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.order = Order.objects.create(
            buyer=self.buyer,
            seller=seller,
            listing=listing,
            item_title=listing.title,
            item_kind=listing.kind,
            unit_price_minor_units=2500,
            quantity=1,
            currency="AFN",
            status=Order.Status.PAID,
            idempotency_key="refund-order-0001",
        )
        self.payment = PaymentAttempt.objects.create(
            order=self.order,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="refund-payment-01",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id="provider-original-transaction-001",
        )
        self.client.force_authenticate(user=self.buyer)
        self.url = f"/api/v1/orders/{self.order.id}/refunds/"

    def create_refund(self, status_value=RefundRequest.Status.REQUESTED):
        reviewed = status_value in {
            RefundRequest.Status.APPROVED,
            RefundRequest.Status.REJECTED,
        }
        return RefundRequest.objects.create(
            order=self.order,
            payment_attempt=self.payment,
            requested_by=self.buyer,
            reviewed_by=self.buyer if reviewed else None,
            amount_minor_units=2500,
            currency="AFN",
            idempotency_key="refund-request-0001",
            reason="The purchased item was not as described.",
            status=status_value,
            review_note="Reviewed by staff." if reviewed else "",
            reviewed_at=timezone.now() if reviewed else None,
        )

    def test_absent_refund_is_an_intentional_documented_404(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data,
            {
                "code": "refund_request_not_found",
                "detail": "No refund request exists.",
            },
        )

    def test_existing_requested_approved_and_rejected_requests_are_returned(self):
        for state in (
            RefundRequest.Status.REQUESTED,
            RefundRequest.Status.APPROVED,
            RefundRequest.Status.REJECTED,
        ):
            with self.subTest(state=state):
                RefundRequest.objects.filter(order=self.order).delete()
                refund = self.create_refund(state)
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["id"], str(refund.id))
                self.assertEqual(response.data["order_id"], str(self.order.id))
                self.assertEqual(response.data["status"], state)
                self.assertEqual(response.data["execution_status"], None)
                self.assertFalse(response.data["provider_refund_executed"])

    def test_execution_state_is_exposed_without_claiming_false_success(self):
        refund = self.create_refund()
        for state, transaction_id, expected_success in (
            (RefundExecution.Status.EXECUTING, None, False),
            (RefundExecution.Status.UNKNOWN, None, False),
            (RefundExecution.Status.REJECTED, None, False),
            (RefundExecution.Status.SUCCEEDED, "provider-refund-transaction-001", True),
        ):
            with self.subTest(state=state):
                RefundExecution.objects.filter(refund_request=refund).delete()
                execution = RefundExecution.objects.create(
                    refund_request=refund,
                    actor=self.buyer,
                    status=state,
                    original_transaction_id=self.payment.provider_transaction_id,
                    provider_refund_transaction_id=transaction_id,
                    amount_minor_units=2500,
                    currency="AFN",
                )
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["execution_status"], execution.status)
                self.assertEqual(response.data["provider_refund_executed"], expected_success)

    def test_unrelated_buyer_cannot_read_another_buyers_refund(self):
        self.create_refund()
        self.client.force_authenticate(user=self.other_buyer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data,
            {"code": "order_not_found", "detail": "Order not found."},
        )

    def test_missing_order_uses_same_non_disclosing_response(self):
        self.client.force_authenticate(user=self.buyer)
        response = self.client.get(
            "/api/v1/orders/00000000-0000-4000-8000-000000000000/refunds/"
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data,
            {"code": "order_not_found", "detail": "Order not found."},
        )
