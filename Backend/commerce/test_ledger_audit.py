import json
from copy import copy
from unittest.mock import patch
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from api.models import Category, Listing, SellerProfile
from commerce.ledger_services import post_hesabpay_order_payment
from commerce.models import LedgerAccount, LedgerEntry, LedgerJournal, Order, PaymentAttempt

User = get_user_model()


class FinancialLedgerAuditTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Ledger audit", slug="ledger-audit")
        seller_user = User.objects.create_user(
            username="audit-seller@example.com",
            email="audit-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        seller = SellerProfile.objects.create(
            user=seller_user, display_name="Audit Seller", is_approved=True
        )
        buyer = User.objects.create_user(
            username="audit-buyer@example.com",
            email="audit-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        listing = Listing.objects.create(
            seller=seller, category=category, title="Audit item",
            summary="Audit test", description="Audit test listing",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=2500,
            currency="AFN", status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.order = Order.objects.create(
            buyer=buyer, seller=seller, listing=listing, item_title=listing.title,
            item_kind=listing.kind, unit_price_minor_units=2500, quantity=1,
            currency="AFN", idempotency_key="audit-order-0001",
            status=Order.Status.PAID,
        )
        self.attempt = PaymentAttempt.objects.create(
            order=self.order, provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="audit-payment-0001", amount_minor_units=2500,
            currency="AFN", provider_transaction_id="audit-txn-0001",
        )
        with override_settings(TREVYQO_PLATFORM_FEE_BPS=1000):
            self.journal, _ = post_hesabpay_order_payment(self.order, self.attempt)

    def create_audit_fixture(self, suffix, *, wrong_seller=None, include_revenue=True):
        order = Order.objects.create(
            buyer=self.order.buyer,
            seller=self.order.seller,
            listing=self.order.listing,
            item_title=self.order.item_title,
            item_kind=self.order.item_kind,
            unit_price_minor_units=2500,
            quantity=1,
            currency="AFN",
            idempotency_key=f"audit-order-{suffix}",
            status=Order.Status.PAID,
        )
        attempt = PaymentAttempt.objects.create(
            order=order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key=f"audit-payment-{suffix}",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id=f"audit-txn-{suffix}",
        )
        journal = LedgerJournal.objects.create(
            order=order,
            payment_attempt=attempt,
            source=LedgerJournal.Source.HESABPAY_PAYMENT,
            provider_transaction_id=attempt.provider_transaction_id,
            gross_minor_units=2500,
            platform_fee_minor_units=250,
            seller_net_minor_units=2250,
            currency="AFN",
            description="Ledger audit fixture",
        )
        clearing, _ = LedgerAccount.objects.get_or_create(
            account_type=LedgerAccount.AccountType.PROVIDER_CLEARING,
            seller=None,
            currency="AFN",
        )
        seller_account, _ = LedgerAccount.objects.get_or_create(
            account_type=LedgerAccount.AccountType.SELLER_PAYABLE,
            seller=wrong_seller or order.seller,
            currency="AFN",
        )
        LedgerEntry.objects.create(
            journal=journal, account=clearing,
            side=LedgerEntry.Side.DEBIT, amount_minor_units=2500,
        )
        LedgerEntry.objects.create(
            journal=journal, account=seller_account,
            side=LedgerEntry.Side.CREDIT, amount_minor_units=2250,
        )
        if include_revenue:
            revenue, _ = LedgerAccount.objects.get_or_create(
                account_type=LedgerAccount.AccountType.PLATFORM_REVENUE,
                seller=None,
                currency="AFN",
            )
            LedgerEntry.objects.create(
                journal=journal, account=revenue,
                side=LedgerEntry.Side.CREDIT, amount_minor_units=250,
            )
        return journal

    def audit(self, *args):
        output = StringIO()
        call_command("audit_financial_ledger", "--format", "json", *args, stdout=output)
        return json.loads(output.getvalue())

    def test_balanced_journal_is_healthy_and_audit_is_read_only(self):
        before = list(LedgerEntry.objects.values_list("id", "side", "amount_minor_units"))
        report = self.audit()
        after = list(LedgerEntry.objects.values_list("id", "side", "amount_minor_units"))
        self.assertEqual(report["healthy_journals"], 1)
        self.assertEqual(report["journals_with_integrity_errors"], 0)
        self.assertEqual(report["automatic_ledger_changes"], 0)
        self.assertEqual(report["provider_calls"], 0)
        self.assertEqual(before, after)

    def test_missing_revenue_entry_is_detected(self):
        corrupt_journal = self.create_audit_fixture(
            "missing-revenue", include_revenue=False
        )
        report = self.audit()
        audited = next(
            journal for journal in report["journals"]
            if journal["journal_id"] == str(corrupt_journal.pk)
        )
        self.assertIn("platform_revenue_entry_mismatch", audited["issues"])

    def test_order_snapshot_mismatch_is_detected_for_legacy_pre_guard_data(self):
        # Simulate a row written before the immutable-snapshot migration existed.
        # Normal application and direct SQL updates must remain blocked by the guard.
        with connection.cursor() as cursor:
            if connection.vendor == "postgresql":
                # TestCase wraps each test in a transaction. Flush deferred FK
                # events before PostgreSQL permits ALTER TABLE on this relation.
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute(
                    "ALTER TABLE commerce_order "
                    "DISABLE TRIGGER commerce_order_snapshot_immutable"
                )
                try:
                    Order.objects.filter(pk=self.order.pk).update(
                        unit_price_minor_units=2600
                    )
                finally:
                    cursor.execute(
                        "ALTER TABLE commerce_order "
                        "ENABLE TRIGGER commerce_order_snapshot_immutable"
                    )
            else:
                cursor.execute(
                    "DROP TRIGGER commerce_order_snapshot_immutable"
                )
                try:
                    Order.objects.filter(pk=self.order.pk).update(
                        unit_price_minor_units=2600
                    )
                finally:
                    cursor.execute(
                        """
                        CREATE TRIGGER commerce_order_snapshot_immutable
                        BEFORE UPDATE OF buyer_id, seller_id, listing_id, item_title,
                            item_kind, unit_price_minor_units, quantity, currency,
                            idempotency_key, created_at
                        ON commerce_order
                        FOR EACH ROW
                        WHEN NEW.buyer_id IS NOT OLD.buyer_id
                            OR NEW.seller_id IS NOT OLD.seller_id
                            OR NEW.listing_id IS NOT OLD.listing_id
                            OR NEW.item_title IS NOT OLD.item_title
                            OR NEW.item_kind IS NOT OLD.item_kind
                            OR NEW.unit_price_minor_units IS NOT OLD.unit_price_minor_units
                            OR NEW.quantity IS NOT OLD.quantity
                            OR NEW.currency IS NOT OLD.currency
                            OR NEW.idempotency_key IS NOT OLD.idempotency_key
                            OR NEW.created_at IS NOT OLD.created_at
                        BEGIN
                            SELECT RAISE(
                                ABORT,
                                'Order purchase snapshot fields are immutable'
                            );
                        END
                        """
                    )

        report = self.audit()
        self.assertIn("order_gross_mismatch", report["journals"][0]["issues"])

    def test_wrong_seller_payable_account_owner_is_detected(self):
        other_user = User.objects.create_user(
            username="audit-other-seller@example.com",
            email="audit-other-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        other_seller = SellerProfile.objects.create(
            user=other_user, display_name="Other Audit Seller", is_approved=True
        )
        corrupt_journal = self.create_audit_fixture(
            "wrong-seller", wrong_seller=other_seller
        )

        report = self.audit()
        audited = next(
            journal for journal in report["journals"]
            if journal["journal_id"] == str(corrupt_journal.pk)
        )
        self.assertIn(
            "seller_payable_account_owner_mismatch",
            audited["issues"],
        )

    def test_payment_attempt_transaction_reference_mismatch_is_detected(self):
        # Simulate corrupted legacy data in memory; PostgreSQL now correctly
        # prevents mutating the persisted provider transaction reference.
        corrupted_attempt = copy(self.attempt)
        corrupted_attempt.provider_transaction_id = "different-provider-transaction"
        corrupted_journal = copy(self.journal)
        corrupted_journal.payment_attempt = corrupted_attempt

        with patch(
            "commerce.management.commands.audit_financial_ledger.LedgerJournal.objects.select_related"
        ) as select_journals:
            queryset = select_journals.return_value
            queryset.prefetch_related.return_value.order_by.return_value.__getitem__.return_value = [
                corrupted_journal
            ]
            report = self.audit()
        self.assertIn(
            "payment_attempt_transaction_mismatch",
            report["journals"][0]["issues"],
        )

    def test_invalid_limit_is_rejected(self):
        with self.assertRaises(Exception):
            self.audit("--limit", "0")
