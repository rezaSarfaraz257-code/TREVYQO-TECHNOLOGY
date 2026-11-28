import json
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from api.models import Category, Listing, SellerProfile
from commerce.ledger_services import post_hesabpay_order_payment
from commerce.models import LedgerAccount, LedgerEntry, Order, PaymentAttempt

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
        LedgerEntry.objects.filter(
            journal=self.journal, account__account_type="platform_revenue"
        ).delete()
        report = self.audit()
        self.assertEqual(report["journals_with_integrity_errors"], 1)
        self.assertIn(
            "platform_revenue_entry_mismatch",
            report["journals"][0]["issues"],
        )

    def test_order_snapshot_mismatch_is_detected(self):
        Order.objects.filter(pk=self.order.pk).update(unit_price_minor_units=2600)
        report = self.audit()
        self.assertIn("order_gross_mismatch", report["journals"][0]["issues"])

    def test_wrong_seller_payable_account_owner_is_detected(self):
        other_user = User.objects.create_user(
            username="audit-other-seller@example.com",
            email="audit-other-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        from api.models import SellerProfile
        other_seller = SellerProfile.objects.create(
            user=other_user, display_name="Other Audit Seller", is_approved=True
        )
        wrong_account = LedgerAccount.objects.create(
            account_type=LedgerAccount.AccountType.SELLER_PAYABLE,
            seller=other_seller,
            currency="AFN",
        )
        LedgerEntry.objects.filter(
            journal=self.journal,
            account__account_type=LedgerAccount.AccountType.SELLER_PAYABLE,
        ).update(account=wrong_account)

        report = self.audit()
        self.assertIn(
            "seller_payable_account_owner_mismatch",
            report["journals"][0]["issues"],
        )

    def test_payment_attempt_transaction_reference_mismatch_is_detected(self):
        PaymentAttempt.objects.filter(pk=self.attempt.pk).update(
            provider_transaction_id="different-provider-transaction"
        )
        report = self.audit()
        self.assertIn(
            "payment_attempt_transaction_mismatch",
            report["journals"][0]["issues"],
        )

    def test_invalid_limit_is_rejected(self):
        with self.assertRaises(Exception):
            self.audit("--limit", "0")
