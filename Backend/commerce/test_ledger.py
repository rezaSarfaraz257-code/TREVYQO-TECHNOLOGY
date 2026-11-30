from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from commerce.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerJournal,
    Order,
    PaymentAttempt,
)

User = get_user_model()


class FinancialLedgerTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Ledger", slug="ledger")
        self.seller_user = User.objects.create_user(
            username="ledger-seller@example.com",
            email="ledger-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Ledger Seller", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="ledger-buyer@example.com",
            email="ledger-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.listing = Listing.objects.create(
            seller=self.seller,
            category=self.category,
            title="Ledger product",
            summary="A ledger test product.",
            description="A product for ledger tests.",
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
            idempotency_key="ledger-order-0001",
            status=Order.Status.PAID,
        )
        self.attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="ledger-payment-0001",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id="ledger-txn-0001",
        )

    def test_verified_payment_posts_balanced_double_entry_and_is_idempotent(self):
        from commerce.ledger_services import post_hesabpay_order_payment

        with override_settings(TREVYQO_PLATFORM_FEE_BPS=1000):
            journal, created = post_hesabpay_order_payment(self.order, self.attempt)
            repeated, repeated_created = post_hesabpay_order_payment(self.order, self.attempt)

        self.assertTrue(created)
        self.assertFalse(repeated_created)
        self.assertEqual(journal.id, repeated.id)
        self.assertEqual(journal.gross_minor_units, 2500)
        self.assertEqual(journal.platform_fee_minor_units, 250)
        self.assertEqual(journal.seller_net_minor_units, 2250)
        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 3)

        debit = sum(
            LedgerEntry.objects.filter(
                journal=journal, side=LedgerEntry.Side.DEBIT
            ).values_list("amount_minor_units", flat=True)
        )
        credit = sum(
            LedgerEntry.objects.filter(
                journal=journal, side=LedgerEntry.Side.CREDIT
            ).values_list("amount_minor_units", flat=True)
        )
        self.assertEqual(debit, 2500)
        self.assertEqual(credit, 2500)
        with self.assertRaises(ValidationError):
            journal.description = "tampered"
            journal.save()
        entry = LedgerEntry.objects.filter(journal=journal).first()
        with self.assertRaises(ValidationError):
            entry.delete()
        account = entry.account
        with self.assertRaises(ValidationError):
            account.currency = "USD"
            account.save()

    def test_idempotent_retry_rejects_ledger_entry_on_wrong_side(self):
        from commerce.ledger_services import LedgerPostingError, post_hesabpay_order_payment

        clearing = LedgerAccount.objects.create(
            account_type=LedgerAccount.AccountType.PROVIDER_CLEARING,
            currency="AFN",
        )
        journal = LedgerJournal.objects.create(
            order=self.order,
            payment_attempt=self.attempt,
            source=LedgerJournal.Source.HESABPAY_PAYMENT,
            provider_transaction_id=self.attempt.provider_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=0,
            seller_net_minor_units=2500,
            currency="AFN",
            description="Intentionally malformed test journal",
        )
        LedgerEntry.objects.create(
            journal=journal,
            account=clearing,
            side=LedgerEntry.Side.CREDIT,
            amount_minor_units=2500,
        )

        with self.assertRaises(LedgerPostingError):
            post_hesabpay_order_payment(self.order, self.attempt)

        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.filter(journal=journal).count(), 1)

    def test_zero_fee_uses_two_lines_and_keeps_full_seller_payable(self):
        from commerce.ledger_services import post_hesabpay_order_payment

        with override_settings(TREVYQO_PLATFORM_FEE_BPS=0):
            journal, _ = post_hesabpay_order_payment(self.order, self.attempt)

        self.assertEqual(journal.platform_fee_minor_units, 0)
        self.assertEqual(journal.seller_net_minor_units, 2500)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertFalse(
            LedgerAccount.objects.filter(
                account_type=LedgerAccount.AccountType.PLATFORM_REVENUE
            ).exists()
        )

    def test_ledger_rejects_unpaid_orders_and_rolls_back(self):
        from commerce.ledger_services import LedgerPostingError, post_hesabpay_order_payment

        self.order.status = Order.Status.AWAITING_PAYMENT
        self.order.save(update_fields=["status"])
        with self.assertRaises(LedgerPostingError):
            post_hesabpay_order_payment(self.order, self.attempt)
        self.assertEqual(LedgerJournal.objects.count(), 0)
        self.assertEqual(LedgerEntry.objects.count(), 0)

    def test_ledger_rejects_payment_amount_snapshot_mismatch(self):
        from commerce.ledger_services import LedgerPostingError, post_hesabpay_order_payment

        # Simulate a legacy/corrupt snapshot at the service boundary without
        # violating the PostgreSQL write-once trigger introduced by this branch.
        from copy import copy

        corrupted_attempt = copy(self.attempt)
        corrupted_attempt.amount_minor_units = 2499
        with patch(
            "commerce.ledger_services.PaymentAttempt.objects.select_for_update"
        ) as locked_attempts:
            locked_attempts.return_value.get.return_value = corrupted_attempt
            with self.assertRaises(LedgerPostingError):
                post_hesabpay_order_payment(self.order, self.attempt)
        self.assertEqual(LedgerJournal.objects.count(), 0)

    def test_seller_ledger_endpoint_is_private_and_read_only(self):
        from commerce.ledger_services import post_hesabpay_order_payment

        with override_settings(TREVYQO_PLATFORM_FEE_BPS=1000):
            post_hesabpay_order_payment(self.order, self.attempt)

        self.client.force_authenticate(user=self.seller_user)
        response = self.client.get("/api/v1/seller/ledger/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["currency"], "AFN")
        self.assertEqual(response.data["payable_balance_minor_units"], 2250)
        self.assertFalse(response.data["payouts_enabled"])
        self.assertEqual(len(response.data["entries"]), 1)
        self.assertEqual(response.data["entries"][0]["side"], LedgerEntry.Side.CREDIT)

        self.client.force_authenticate(user=self.buyer)
        denied = self.client.get("/api/v1/seller/ledger/")
        self.assertEqual(denied.status_code, 404)

    def test_idempotent_retry_rejects_incomplete_existing_journal(self):
        from commerce.ledger_services import LedgerPostingError, post_hesabpay_order_payment

        clearing = LedgerAccount.objects.create(
            account_type=LedgerAccount.AccountType.PROVIDER_CLEARING,
            currency="AFN",
        )
        journal = LedgerJournal.objects.create(
            order=self.order,
            payment_attempt=self.attempt,
            source=LedgerJournal.Source.HESABPAY_PAYMENT,
            provider_transaction_id=self.attempt.provider_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=250,
            seller_net_minor_units=2250,
            currency="AFN",
            description="Intentionally incomplete test journal",
        )
        LedgerEntry.objects.create(
            journal=journal,
            account=clearing,
            side=LedgerEntry.Side.DEBIT,
            amount_minor_units=2500,
        )

        with self.assertRaises(LedgerPostingError):
            post_hesabpay_order_payment(self.order, self.attempt)

        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.filter(journal=journal).count(), 1)


    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_direct_mutation_of_posted_ledger(self):
        from commerce.ledger_services import post_hesabpay_order_payment

        with override_settings(TREVYQO_PLATFORM_FEE_BPS=1000):
            journal, _ = post_hesabpay_order_payment(self.order, self.attempt)
        entry = LedgerEntry.objects.filter(journal=journal).first()
        account = entry.account

        statements = (
            (
                "UPDATE commerce_ledgerentry SET amount_minor_units = 1 WHERE id = %s",
                [str(entry.pk)],
            ),
            (
                "UPDATE commerce_ledgeraccount SET currency = 'USD' WHERE id = %s",
                [str(account.pk)],
            ),
            (
                "UPDATE commerce_ledgerjournal SET description = 'tampered' WHERE id = %s",
                [str(journal.pk)],
            ),
        )
        for sql, params in statements:
            with self.subTest(sql=sql):
                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(sql, params)

        entry.refresh_from_db()
        account.refresh_from_db()
        journal.refresh_from_db()
        self.assertGreater(entry.amount_minor_units, 0)
        self.assertEqual(account.currency, "AFN")
        self.assertNotEqual(journal.description, "tampered")


    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger enforcement only")
    def test_database_rejects_truncate_of_financial_audit_and_ledger_tables(self):
        from commerce.ledger_services import post_hesabpay_order_payment

        journal, _ = post_hesabpay_order_payment(self.order, self.attempt)
        entry = LedgerEntry.objects.filter(journal=journal).first()
        # PostgreSQL rejects truncating a referenced parent table by itself
        # before a trigger can run. Include its referencing child table so each
        # assertion exercises the append-only trigger, not the FK restriction.
        statements = (
            "TRUNCATE commerce_paymentevent",
            "TRUNCATE commerce_ledgerentry",
            "TRUNCATE commerce_ledgerreversalentry, commerce_ledgerreversaljournal, commerce_ledgerentry, commerce_ledgerjournal",
            "TRUNCATE commerce_ledgerreversalentry, commerce_ledgerreversaljournal, commerce_ledgerentry, commerce_ledgeraccount",
            "TRUNCATE commerce_refundreviewevent",
            "TRUNCATE commerce_refundexecutionevent",
            "TRUNCATE commerce_ledgerreversalentry, commerce_ledgerreversaljournal",
            "TRUNCATE commerce_ledgerreversalentry, commerce_ledgerreversaljournal, commerce_refundexecutionevent, commerce_refundexecution",
        )
        for sql in statements:
            with self.subTest(sql=sql):
                with self.assertRaises(DatabaseError) as raised:
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            # Flush deferred FK events first so the failure below
                            # proves the BEFORE TRUNCATE guard is enforcing policy.
                            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                            cursor.execute(sql)
                self.assertIn(
                    "Financial audit and posted ledger records are append-only",
                    str(raised.exception),
                )

        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertGreater(LedgerEntry.objects.filter(journal=journal).count(), 0)
        self.assertTrue(LedgerAccount.objects.filter(pk=entry.account_id).exists())
