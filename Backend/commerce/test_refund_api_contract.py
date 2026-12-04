from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from .models import (
    LedgerAccount,
    LedgerEntry,
    LedgerJournal,
    LedgerReversalEntry,
    LedgerReversalJournal,
    Order,
    PaymentAttempt,
    RefundExecution,
    RefundRequest,
)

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

    def create_order_payment(self, index):
        order = Order.objects.create(
            buyer=self.buyer,
            seller=self.order.seller,
            listing=self.order.listing,
            item_title=self.order.item_title,
            item_kind=self.order.item_kind,
            unit_price_minor_units=self.order.unit_price_minor_units,
            quantity=1,
            currency=self.order.currency,
            status=Order.Status.PAID,
            idempotency_key=f"refund-order-{index:04d}",
        )
        payment = PaymentAttempt.objects.create(
            order=order,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key=f"refund-payment-{index:04d}",
            amount_minor_units=order.total_minor_units,
            currency=order.currency,
            provider_transaction_id=f"provider-original-transaction-{index:04d}",
        )
        return order, payment

    def create_refund(self, order=None, payment=None, status_value=RefundRequest.Status.REQUESTED, index=1):
        order = order or self.order
        payment = payment or self.payment
        reviewed = status_value in {
            RefundRequest.Status.APPROVED,
            RefundRequest.Status.REJECTED,
        }
        return RefundRequest.objects.create(
            order=order,
            payment_attempt=payment,
            requested_by=self.buyer,
            reviewed_by=self.buyer if reviewed else None,
            amount_minor_units=2500,
            currency="AFN",
            idempotency_key=f"refund-request-{index:04d}",
            reason="The purchased item was not as described.",
            status=status_value,
            review_note="Reviewed by staff." if reviewed else "",
            reviewed_at=timezone.now() if reviewed else None,
        )

    def create_balanced_reversal(self, execution, order, payment, *, include_credit=True):
        clearing = LedgerAccount.objects.create(
            account_type=LedgerAccount.AccountType.PROVIDER_CLEARING,
            currency="AFN",
        )
        seller_payable = LedgerAccount.objects.create(
            account_type=LedgerAccount.AccountType.SELLER_PAYABLE,
            seller=order.seller,
            currency="AFN",
        )
        original = LedgerJournal.objects.create(
            order=order,
            payment_attempt=payment,
            source=LedgerJournal.Source.HESABPAY_PAYMENT,
            provider_transaction_id=payment.provider_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=0,
            seller_net_minor_units=2500,
            currency="AFN",
            description="Verified original payment journal.",
        )
        LedgerEntry.objects.create(
            journal=original,
            account=clearing,
            side=LedgerEntry.Side.DEBIT,
            amount_minor_units=2500,
        )
        LedgerEntry.objects.create(
            journal=original,
            account=seller_payable,
            side=LedgerEntry.Side.CREDIT,
            amount_minor_units=2500,
        )
        reversal = LedgerReversalJournal.objects.create(
            execution=execution,
            original_journal=original,
            provider_refund_transaction_id=execution.provider_refund_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=0,
            seller_net_minor_units=2500,
            currency="AFN",
            description="Provider-confirmed refund reversal.",
        )
        LedgerReversalEntry.objects.create(
            journal=reversal,
            account=seller_payable,
            side=LedgerReversalEntry.Side.DEBIT,
            amount_minor_units=2500,
        )
        if include_credit:
            LedgerReversalEntry.objects.create(
                journal=reversal,
                account=clearing,
                side=LedgerReversalEntry.Side.CREDIT,
                amount_minor_units=2500,
            )
        return reversal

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
        for index, state in enumerate((
            RefundRequest.Status.REQUESTED,
            RefundRequest.Status.APPROVED,
            RefundRequest.Status.REJECTED,
        ), start=10):
            with self.subTest(state=state):
                order, payment = self.create_order_payment(index)
                refund = self.create_refund(order, payment, state, index)
                response = self.client.get(f"/api/v1/orders/{order.id}/refunds/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["id"], str(refund.id))
                self.assertEqual(response.data["order_id"], str(order.id))
                self.assertEqual(response.data["status"], state)
                self.assertIsNone(response.data["execution_status"])
                self.assertFalse(response.data["provider_refund_executed"])

    def test_execution_status_never_claims_success_without_a_balanced_reversal(self):
        for index, (state, transaction_id) in enumerate((
            (RefundExecution.Status.EXECUTING, None),
            (RefundExecution.Status.UNKNOWN, None),
            (RefundExecution.Status.REJECTED, None),
            (RefundExecution.Status.SUCCEEDED, "provider-refund-transaction-001"),
        ), start=20):
            with self.subTest(state=state):
                order, payment = self.create_order_payment(index)
                refund = self.create_refund(order, payment, index=index)
                execution = RefundExecution.objects.create(
                    refund_request=refund,
                    actor=self.buyer,
                    status=state,
                    original_transaction_id=payment.provider_transaction_id,
                    provider_refund_transaction_id=transaction_id,
                    amount_minor_units=2500,
                    currency="AFN",
                )
                response = self.client.get(f"/api/v1/orders/{order.id}/refunds/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["execution_status"], execution.status)
                self.assertFalse(response.data["provider_refund_executed"])

    def test_provider_refund_success_requires_matching_balanced_ledger_reversal(self):
        order, payment = self.create_order_payment(30)
        refund = self.create_refund(order, payment, index=30)
        execution = RefundExecution.objects.create(
            refund_request=refund,
            actor=self.buyer,
            status=RefundExecution.Status.SUCCEEDED,
            original_transaction_id=payment.provider_transaction_id,
            provider_refund_transaction_id="provider-refund-transaction-030",
            amount_minor_units=2500,
            currency="AFN",
        )
        self.create_balanced_reversal(execution, order, payment)

        response = self.client.get(f"/api/v1/orders/{order.id}/refunds/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["execution_status"], RefundExecution.Status.SUCCEEDED)
        self.assertTrue(response.data["provider_refund_executed"])

    def test_unbalanced_ledger_reversal_does_not_claim_provider_refund_success(self):
        order, payment = self.create_order_payment(31)
        refund = self.create_refund(order, payment, index=31)
        execution = RefundExecution.objects.create(
            refund_request=refund,
            actor=self.buyer,
            status=RefundExecution.Status.SUCCEEDED,
            original_transaction_id=payment.provider_transaction_id,
            provider_refund_transaction_id="provider-refund-transaction-031",
            amount_minor_units=2500,
            currency="AFN",
        )
        self.create_balanced_reversal(execution, order, payment, include_credit=False)

        response = self.client.get(f"/api/v1/orders/{order.id}/refunds/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["provider_refund_executed"])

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
