import json
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from api.models import Category, Listing, SellerProfile
from commerce.ledger_services import post_hesabpay_order_payment
from commerce.models import LedgerJournal, Order, PaymentAttempt

User = get_user_model()


class FinancialReconciliationTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Reconciliation", slug="reconciliation")
        seller_user = User.objects.create_user(
            username="recon-seller@example.com",
            email="recon-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=seller_user, display_name="Reconciliation Seller", is_approved=True
        )
        buyer = User.objects.create_user(
            username="recon-buyer@example.com",
            email="recon-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        listing = Listing.objects.create(
            seller=self.seller,
            category=self.category,
            title="Reconciliation item",
            summary="A provider reconciliation test item.",
            description="Used to test provider and ledger matching.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=2500,
            currency="AFN",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.order = Order.objects.create(
            buyer=buyer,
            seller=self.seller,
            listing=listing,
            item_title=listing.title,
            item_kind=listing.kind,
            unit_price_minor_units=2500,
            quantity=1,
            currency="AFN",
            idempotency_key="recon-order-0001",
            status=Order.Status.PAID,
        )
        self.attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.SUCCEEDED,
            idempotency_key="recon-payment-0001",
            amount_minor_units=2500,
            currency="AFN",
            provider_transaction_id="recon-txn-0001",
        )
        with override_settings(TREVYQO_PLATFORM_FEE_BPS=0):
            self.journal, _ = post_hesabpay_order_payment(self.order, self.attempt)

    @patch("commerce.management.commands.reconcile_financial_ledger.get_transaction_detail")
    def test_exact_provider_and_ledger_match_is_only_operator_candidate(self, lookup):
        lookup.return_value = {
            "hesab_transaction_id": "recon-txn-0001",
            "to_account_number": "merchant-account-001",
            "amount": "25.00",
            "status": 1,
        }
        output = StringIO()
        with override_settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-account-001",
        ):
            call_command("reconcile_financial_ledger", "--format", "json", stdout=output)

        report = json.loads(output.getvalue())
        self.assertTrue(report["read_only"])
        self.assertEqual(report["matched_for_operator_review"], 1)
        self.assertEqual(report["automatic_ledger_changes"], 0)
        self.assertEqual(report["refunds_executed"], 0)
        self.assertEqual(report["items"][0]["provider_status_raw"], 1)
        self.assertEqual(LedgerJournal.objects.count(), 1)
        self.assertEqual(self.order.status, Order.Status.PAID)
        lookup.assert_called_once_with("recon-txn-0001")

    @patch("commerce.management.commands.reconcile_financial_ledger.get_transaction_detail")
    def test_provider_amount_or_receiver_mismatch_requires_manual_review(self, lookup):
        lookup.return_value = {
            "hesab_transaction_id": "recon-txn-0001",
            "to_account_number": "wrong-account",
            "amount": "24.00",
            "status": 1,
        }
        output = StringIO()
        with override_settings(
            HESABPAY_API_KEY="server-only-key",
            HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-account-001",
        ):
            call_command("reconcile_financial_ledger", "--format", "json", stdout=output)

        item = json.loads(output.getvalue())["items"][0]
        self.assertEqual(item["decision"], "manual_review_required")
        self.assertFalse(item["provider_receiver_matches"])
        self.assertFalse(item["provider_amount_matches"])
        self.assertEqual(LedgerJournal.objects.count(), 1)

    def test_reconciliation_requires_credentials_and_valid_limit(self):
        with override_settings(HESABPAY_API_KEY=""):
            with self.assertRaises(CommandError):
                call_command("reconcile_financial_ledger")
        with override_settings(HESABPAY_API_KEY="server-only-key"):
            with self.assertRaises(CommandError):
                call_command("reconcile_financial_ledger", "--limit", "0")
