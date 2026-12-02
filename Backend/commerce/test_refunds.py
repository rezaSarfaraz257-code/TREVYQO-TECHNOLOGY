from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from commerce.ledger_services import post_hesabpay_order_payment
from commerce.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerJournal,
    Order,
    PaymentAttempt,
    RefundRequest,
    RefundReviewEvent,
    RefundExecution,
    LedgerReversalJournal,
)

User = get_user_model()


class RefundWorkflowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Refunds", slug="refunds")
        self.seller_user = User.objects.create_user(
            username="refund-seller@example.com",
            email="refund-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Refund Seller", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="refund-buyer@example.com",
            email="refund-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.other_buyer = User.objects.create_user(
            username="refund-other@example.com",
            email="refund-other@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.staff = User.objects.create_user(
            username="refund-staff@example.com",
            email="refund-staff@example.com",
            password="Safe-Unique-Password-91!",
            is_staff=True,
        )
        self.listing = Listing.objects.create(
            seller=self.seller,
            category=self.category,
            title="Refundable digital product",
            summary="A refund workflow test product.",
            description="A product used to validate refund request safety.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=2500,
            currency="AFN",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.order = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            listing=self.listing,
            item_title=self.listing.title,
            item_kind=self.listing.kind,
            unit_price_minor_units=2500,
            quantity=1,
            currency="AFN",
            idempotency_key="refund-order-0001",
            status=Order.Status.PAID,
        )
        self.attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="refund-payment-0001",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id="refund-provider-txn-001",
        )
        with override_settings(TREVYQO_PLATFORM_FEE_BPS=0):
            self.journal, _ = post_hesabpay_order_payment(self.order, self.attempt)

    def request_refund(self, client=None, key="refund-idem-0001", reason="Digital item unavailable"):
        client = client or self.client
        return client.post(
            f"/api/v1/orders/{self.order.id}/refunds/",
            {"reason": reason},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_buyer_can_request_full_refund_once_and_retry_is_idempotent(self):
        self.client.force_authenticate(user=self.buyer)
        first = self.request_refund()
        retry = self.request_refund()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(first.data["id"], retry.data["id"])
        self.assertEqual(first.data["amount_minor_units"], 2500)
        self.assertEqual(first.data["status"], RefundRequest.Status.REQUESTED)
        self.assertFalse(first.data["provider_refund_executed"])
        self.assertEqual(RefundRequest.objects.count(), 1)
        self.assertEqual(RefundReviewEvent.objects.count(), 0)

    def test_other_buyer_cannot_request_or_read_refund_for_order(self):
        self.client.force_authenticate(user=self.other_buyer)
        denied = self.request_refund()
        self.assertEqual(denied.status_code, 404)
        hidden = self.client.get(f"/api/v1/orders/{self.order.id}/refunds/")
        self.assertEqual(hidden.status_code, 404)

    def test_request_requires_successful_payment_ledger_and_paid_order(self):
        self.client.force_authenticate(user=self.buyer)
        self.order.status = Order.Status.AWAITING_PAYMENT
        self.order.save(update_fields=["status"])
        denied = self.request_refund(key="refund-unpaid-001")
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(RefundRequest.objects.count(), 0)

    def test_refund_request_rejects_corrupted_existing_ledger_entries(self):
        corrupt_order = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            listing=self.listing,
            item_title=self.listing.title,
            item_kind=self.listing.kind,
            unit_price_minor_units=2500,
            quantity=1,
            currency="AFN",
            idempotency_key="refund-corrupt-order-001",
            status=Order.Status.PAID,
        )
        corrupt_attempt = PaymentAttempt.objects.create(
            order=corrupt_order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="refund-corrupt-payment-001",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id="refund-corrupt-provider-txn-001",
        )
        clearing = LedgerAccount.objects.get(
            account_type=LedgerAccount.AccountType.PROVIDER_CLEARING,
            currency="AFN",
        )
        corrupt_journal = LedgerJournal.objects.create(
            order=corrupt_order,
            payment_attempt=corrupt_attempt,
            source=LedgerJournal.Source.HESABPAY_PAYMENT,
            provider_transaction_id=corrupt_attempt.provider_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=0,
            seller_net_minor_units=2500,
            currency="AFN",
            description="Intentionally incomplete journal fixture",
        )
        LedgerEntry.objects.create(
            journal=corrupt_journal,
            account=clearing,
            side=LedgerEntry.Side.DEBIT,
            amount_minor_units=2500,
        )

        self.client.force_authenticate(user=self.buyer)
        response = self.client.post(
            f"/api/v1/orders/{corrupt_order.id}/refunds/",
            {"reason": "Ledger verification must fail closed."},
            format="json",
            HTTP_IDEMPOTENCY_KEY="refund-corrupt-ledger-001",
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(RefundRequest.objects.filter(order=corrupt_order).count(), 0)
        self.assertEqual(LedgerJournal.objects.filter(order=corrupt_order).count(), 1)

    def test_different_idempotency_key_cannot_create_second_refund(self):
        self.client.force_authenticate(user=self.buyer)
        first = self.request_refund()
        second = self.request_refund(key="refund-idem-0002")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(RefundRequest.objects.count(), 1)

    def test_staff_approval_is_a_review_only_and_does_not_execute_refund(self):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund()
        refund_id = requested.data["id"]

        self.client.force_authenticate(user=self.staff)
        reviewed = self.client.post(
            f"/api/v1/staff/refunds/{refund_id}/review/",
            {"decision": "approved", "note": "Approved for manual provider review."},
            format="json",
        )
        self.assertEqual(reviewed.status_code, 200)
        self.assertEqual(reviewed.data["status"], RefundRequest.Status.APPROVED)
        self.assertFalse(reviewed.data["provider_refund_executed"])
        self.assertEqual(RefundReviewEvent.objects.count(), 1)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)

    def test_requester_cannot_review_own_refund_even_if_staff(self):
        self.buyer.is_staff = True
        self.buyer.save(update_fields=["is_staff"])
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund()
        response = self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(RefundReviewEvent.objects.count(), 0)

    def test_non_staff_cannot_review_refund(self):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund()
        self.client.force_authenticate(user=self.seller_user)
        response = self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "rejected"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_refund_request_facts_cannot_be_edited_or_deleted(self):
        self.client.force_authenticate(user=self.buyer)
        response = self.request_refund()
        refund = RefundRequest.objects.get(pk=response.data["id"])
        refund.reason = "tampered reason"
        with self.assertRaises(ValidationError):
            refund.save()
        with self.assertRaises(ValidationError):
            refund.delete()

    def test_review_event_is_append_only_and_second_decision_is_rejected(self):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund()
        self.client.force_authenticate(user=self.staff)
        url = f"/api/v1/staff/refunds/{requested.data['id']}/review/"
        approved = self.client.post(url, {"decision": "approved"}, format="json")
        repeated = self.client.post(url, {"decision": "rejected"}, format="json")
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(repeated.status_code, 409)
        event = RefundReviewEvent.objects.get()
        with self.assertRaises(ValidationError):
            event.delete()


    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_direct_refund_review_event_mutation(self):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-db-append-only")
        self.client.force_authenticate(user=self.staff)
        response = self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        event = RefundReviewEvent.objects.get(refund_request_id=requested.data["id"])

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_refundreviewevent SET note = %s WHERE id = %s",
                        ["tampered", str(event.pk)],
                    )
        event.refresh_from_db()
        self.assertNotEqual(event.note, "tampered")

    def test_database_rejects_invalid_refund_review_decision(self):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-invalid-decision")
        refund = RefundRequest.objects.get(pk=requested.data["id"])

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RefundReviewEvent.objects.create(
                    refund_request=refund,
                    actor=self.staff,
                    decision="pending",
                )


    @override_settings(
        HESABPAY_REFUNDS_ENABLED=True,
        HESABPAY_ENVIRONMENT="sandbox",
        HESABPAY_API_KEY="sandbox-test-api-key",
        HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-test-account",
        HESABPAY_SUCCESS_TRANSACTION_STATUS="10",
        HESABPAY_RECEIVED_AMOUNT_MATCH_MODE="checkout_total",
    )
    @patch("commerce.refund_services.get_transaction_detail")
    @patch("commerce.refund_services.refund_transaction")
    def test_confirmed_refund_posts_balanced_immutable_reversal(self, provider_refund, transaction_lookup):
        from commerce.refund_services import execute_approved_refund

        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-execute-0001")
        self.client.force_authenticate(user=self.staff)
        reviewed = self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"}, format="json",
        )
        self.assertEqual(reviewed.status_code, 200)
        transaction_lookup.return_value = {
            "hesab_transaction_id": self.attempt.provider_transaction_id,
            "to_account_number": "merchant-test-account",
            "status": 10,
            "amount": "25.00",
        }
        provider_refund.return_value = {
            "transaction_id": "sandbox-refund-transaction-001",
            "message": "Refund successful",
        }
        execution = execute_approved_refund(
            refund_id=requested.data["id"], actor=self.staff, receiver_pin="123456"
        )
        self.assertEqual(execution.status, RefundExecution.Status.SUCCEEDED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.REFUNDED)
        reversal = LedgerReversalJournal.objects.get(execution=execution)
        rows = list(reversal.entries.all())
        self.assertEqual(sum(row.amount_minor_units for row in rows if row.side == "debit"), 2500)
        self.assertEqual(sum(row.amount_minor_units for row in rows if row.side == "credit"), 2500)
        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(LedgerReversalJournal.objects.count(), 1)
        provider_refund.assert_called_once_with(self.attempt.provider_transaction_id, "123456")

    @override_settings(
        HESABPAY_REFUNDS_ENABLED=True,
        HESABPAY_ENVIRONMENT="sandbox",
        HESABPAY_API_KEY="sandbox-test-api-key",
        HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-test-account",
        HESABPAY_SUCCESS_TRANSACTION_STATUS="10",
        HESABPAY_RECEIVED_AMOUNT_MATCH_MODE="checkout_total",
    )
    @patch("commerce.refund_services.get_transaction_detail")
    @patch("commerce.refund_services.refund_transaction")
    def test_unknown_provider_outcome_is_not_retried(self, provider_refund, transaction_lookup):
        from commerce.refund_services import execute_approved_refund, RefundConflict
        from commerce.providers.hesabpay import HesabPayUnavailable

        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-execute-0002")
        self.client.force_authenticate(user=self.staff)
        self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"}, format="json",
        )
        transaction_lookup.return_value = {
            "hesab_transaction_id": self.attempt.provider_transaction_id,
            "to_account_number": "merchant-test-account",
            "status": 10,
            "amount": "25.00",
        }
        provider_refund.side_effect = HesabPayUnavailable("timeout")
        execution = execute_approved_refund(
            refund_id=requested.data["id"], actor=self.staff, receiver_pin="123456"
        )
        self.assertEqual(execution.status, RefundExecution.Status.UNKNOWN)
        with self.assertRaises(RefundConflict):
            execute_approved_refund(
                refund_id=requested.data["id"], actor=self.staff, receiver_pin="123456"
            )
        provider_refund.assert_called_once()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)

    @override_settings(HESABPAY_REFUNDS_ENABLED=False)
    def test_refund_execution_is_disabled_by_default(self):
        from commerce.refund_services import execute_approved_refund, RefundWorkflowError

        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-execute-disabled")
        self.client.force_authenticate(user=self.staff)
        self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"}, format="json",
        )
        with self.assertRaises(RefundWorkflowError):
            execute_approved_refund(
                refund_id=requested.data["id"], actor=self.staff, receiver_pin="123456"
            )

    @override_settings(
        HESABPAY_REFUNDS_ENABLED=True,
        HESABPAY_ENVIRONMENT="sandbox",
        HESABPAY_API_KEY="sandbox-test-api-key",
        HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-test-account",
        HESABPAY_SUCCESS_TRANSACTION_STATUS="10",
        HESABPAY_RECEIVED_AMOUNT_MATCH_MODE="checkout_total",
    )
    @patch("commerce.refund_services.get_transaction_detail")
    @patch("commerce.refund_services.refund_transaction")
    def test_wrong_receiver_or_amount_blocks_provider_refund(self, provider_refund, transaction_lookup):
        from commerce.refund_services import execute_approved_refund, RefundNotEligible

        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-execute-mismatch")
        self.client.force_authenticate(user=self.staff)
        self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"}, format="json",
        )
        transaction_lookup.return_value = {
            "hesab_transaction_id": self.attempt.provider_transaction_id,
            "to_account_number": "different-account",
            "status": 10,
            "amount": "25.00",
        }
        with self.assertRaises(RefundNotEligible):
            execute_approved_refund(
                refund_id=requested.data["id"], actor=self.staff, receiver_pin="123456"
            )
        provider_refund.assert_not_called()
        self.assertEqual(RefundExecution.objects.count(), 0)


    @override_settings(
        HESABPAY_REFUNDS_ENABLED=True,
        HESABPAY_ENVIRONMENT="sandbox",
        HESABPAY_API_KEY="sandbox-test-api-key",
        HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-test-account",
        HESABPAY_SUCCESS_TRANSACTION_STATUS="10",
    )
    @patch("commerce.refund_services.get_transaction_detail")
    def test_unknown_refund_can_be_reconciled_without_resubmitting_refund(self, lookup):
        from commerce.refund_services import reconcile_unknown_refund_execution

        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key="refund-reconcile-0001")
        self.client.force_authenticate(user=self.staff)
        self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"}, format="json",
        )
        refund = RefundRequest.objects.get(pk=requested.data["id"])
        execution = RefundExecution.objects.create(
            refund_request=refund, actor=self.staff,
            status=RefundExecution.Status.EXECUTING,
            original_transaction_id=self.attempt.provider_transaction_id,
            amount_minor_units=2500, currency="AFN",
            provider_message="Worker interrupted during provider request.",
        )
        lookup.return_value = {
            "hesab_transaction_id": "sandbox-refund-transaction-reconciled",
            "from_account_number": "merchant-test-account",
            "to_account_number": "customer-test-account",
            "status": 10,
            "amount": "25.00",
        }
        reconciled = reconcile_unknown_refund_execution(
            execution_id=execution.id,
            actor=self.staff,
            provider_refund_transaction_id="sandbox-refund-transaction-reconciled",
        )
        self.assertEqual(reconciled.status, RefundExecution.Status.SUCCEEDED)
        self.assertEqual(reconciled.provider_refund_transaction_id, "sandbox-refund-transaction-reconciled")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.REFUNDED)
        self.assertEqual(LedgerReversalJournal.objects.count(), 1)
        lookup.assert_called_once_with("sandbox-refund-transaction-reconciled")


    def _create_refund_execution_for_database_guard(self, key):
        self.client.force_authenticate(user=self.buyer)
        requested = self.request_refund(key=key)
        self.assertIn(requested.status_code, (200, 201))
        self.client.force_authenticate(user=self.staff)
        reviewed = self.client.post(
            f"/api/v1/staff/refunds/{requested.data['id']}/review/",
            {"decision": "approved"},
            format="json",
        )
        self.assertEqual(reviewed.status_code, 200)
        refund = RefundRequest.objects.get(pk=requested.data["id"])
        return RefundExecution.objects.create(
            refund_request=refund,
            actor=self.staff,
            status=RefundExecution.Status.EXECUTING,
            original_transaction_id=self.attempt.provider_transaction_id,
            amount_minor_units=2500,
            currency="AFN",
        )

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_refund_execution_financial_fact_mutation(self):
        execution = self._create_refund_execution_for_database_guard(
            "refund-db-immutable-facts"
        )
        mutations = (
            ("amount_minor_units", 2600),
            ("currency", "USD"),
            ("original_transaction_id", "replacement-original-txn"),
        )
        for column, value in mutations:
            with self.subTest(column=column):
                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(
                                f"UPDATE commerce_refundexecution SET {column} = %s WHERE id = %s",
                                [value, str(execution.pk)],
                            )
                execution.refresh_from_db()
                self.assertEqual(getattr(execution, column), {
                    "amount_minor_units": 2500,
                    "currency": "AFN",
                    "original_transaction_id": self.attempt.provider_transaction_id,
                }[column])

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_refund_execution_provider_reference_is_write_once(self):
        execution = self._create_refund_execution_for_database_guard(
            "refund-db-provider-reference"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE commerce_refundexecution SET provider_refund_transaction_id = %s WHERE id = %s",
                ["verified-refund-txn-001", str(execution.pk)],
            )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_refundexecution SET provider_refund_transaction_id = %s WHERE id = %s",
                        ["attacker-replacement-txn", str(execution.pk)],
                    )
        execution.refresh_from_db()
        self.assertEqual(
            execution.provider_refund_transaction_id, "verified-refund-txn-001"
        )

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_refund_execution_terminal_records_are_immutable(self):
        execution = self._create_refund_execution_for_database_guard(
            "refund-db-terminal-record"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE commerce_refundexecution SET status = %s, completed_at = CURRENT_TIMESTAMP WHERE id = %s",
                [RefundExecution.Status.SUCCEEDED, str(execution.pk)],
            )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_refundexecution SET provider_message = %s WHERE id = %s",
                        ["attempted historical rewrite", str(execution.pk)],
                    )
        execution.refresh_from_db()
        self.assertEqual(execution.status, RefundExecution.Status.SUCCEEDED)


    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_invalid_refund_execution_state_transition(self):
        execution = self._create_refund_execution_for_database_guard(
            "refund-db-invalid-transition"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE commerce_refundexecution SET status = %s WHERE id = %s",
                [RefundExecution.Status.UNKNOWN, str(execution.pk)],
            )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_refundexecution SET status = %s WHERE id = %s",
                        [RefundExecution.Status.REJECTED, str(execution.pk)],
                    )
        execution.refresh_from_db()
        self.assertEqual(execution.status, RefundExecution.Status.UNKNOWN)
