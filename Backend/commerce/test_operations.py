import json
import tempfile
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from api.models import Category, Listing, SellerProfile
from commerce.models import DigitalAsset, Order, PaymentAttempt, PaymentEvent
from commerce.storage import PrivateAssetStorage

User = get_user_model()


class CommerceOperationsTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.asset_storage = DigitalAsset._meta.get_field("file").storage
        self.original_storage_location = self.asset_storage._backend._location
        self.asset_storage._backend._location = self.temp_dir.name
        self.asset_storage._backend.__dict__.pop("location", None)
        self.category = Category.objects.create(name="Operations", slug="operations")
        self.seller_user = User.objects.create_user(
            username="ops-seller@example.com",
            email="ops-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Operations Seller", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="ops-buyer@example.com",
            email="ops-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.listing = Listing.objects.create(
            seller=self.seller,
            category=self.category,
            title="Operations asset",
            summary="An operations test asset.",
            description="An asset for read-only operations tests.",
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
            idempotency_key="ops-order-0001",
        )

    def tearDown(self):
        self.asset_storage._backend._location = self.original_storage_location
        self.asset_storage._backend.__dict__.pop("location", None)
        self.temp_dir.cleanup()

    def test_audit_command_is_json_read_only_and_reports_unresolved_payment(self):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.REVIEW_REQUIRED,
            idempotency_key="ops-payment-0001",
            amount_minor_units=2500,
            currency="AFN",
            failure_code="merchant_transfer_requires_reconciliation",
        )
        output = StringIO()
        call_command("audit_commerce_state", "--format", "json", stdout=output)
        report = json.loads(output.getvalue())

        self.assertTrue(report["read_only"])
        self.assertEqual(report["payment_reconciliation"]["unresolved_count"], 1)
        self.assertEqual(
            report["payment_reconciliation"]["items"][0]["attempt_id"], str(attempt.id)
        )
        self.assertEqual(
            report["payment_reconciliation"]["automatic_payment_state_changes"], 0
        )
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW_REQUIRED)
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

    def test_private_storage_never_exposes_a_public_url_or_filesystem_path(self):
        with override_settings(PRIVATE_ASSET_STORAGE_BACKEND="filesystem"):
            storage = PrivateAssetStorage()
        with self.assertRaises(ValueError):
            storage.url("listing-assets/private.zip")
        self.assertTrue(storage.path("listing-assets/private.zip").endswith("private.zip"))

    def test_s3_storage_uses_private_bucket_and_short_lived_signed_urls(self):
        with override_settings(
            PRIVATE_ASSET_STORAGE_BACKEND="s3",
            PRIVATE_ASSET_STORAGE_BUCKET="trevyqo-private-test",
            PRIVATE_ASSET_STORAGE_REGION="us-east-1",
            PRIVATE_ASSET_STORAGE_ENDPOINT_URL="",
            PRIVATE_ASSET_STORAGE_PATH_STYLE=False,
        ):
            with patch("storages.backends.s3.S3Storage") as s3_storage:
                storage = PrivateAssetStorage()
        self.assertIsNotNone(storage)
        kwargs = s3_storage.call_args.kwargs
        self.assertEqual(kwargs["bucket_name"], "trevyqo-private-test")
        self.assertIsNone(kwargs["default_acl"])
        self.assertTrue(kwargs["querystring_auth"])
        self.assertEqual(kwargs["querystring_expire"], 60)
        self.assertIsNone(kwargs["custom_domain"])
        self.assertEqual(kwargs["object_parameters"]["ServerSideEncryption"], "AES256")
        with self.assertRaises(ValueError):
            storage.path("listing-assets/private.zip")

    def test_audit_command_validates_limits(self):
        with self.assertRaises(CommandError):
            call_command("audit_commerce_state", "--limit", "0")
        with self.assertRaises(CommandError):
            call_command("audit_commerce_state", "--stale-minutes", "0")


    def test_audit_reports_scanning_assets_with_missing_claim_timestamp(self):
        asset = DigitalAsset.objects.create(
            listing=self.listing,
            uploaded_by=self.seller_user,
            file=SimpleUploadedFile("stale.zip", b"scan me"),
            original_filename="stale.zip",
            size_bytes=7,
        )
        asset.scan_status = DigitalAsset.ScanStatus.SCANNING
        asset.scan_started_at = None
        asset.save(update_fields=["scan_status", "scan_started_at"])

        output = StringIO()
        call_command("audit_commerce_state", "--format", "json", stdout=output)
        report = json.loads(output.getvalue())

        self.assertEqual(report["asset_scanning"]["stale_count"], 1)
        self.assertEqual(report["asset_scanning"]["items"][0]["asset_id"], str(asset.id))


    @patch("commerce.management.commands.reconcile_hesabpay_attempts.get_transaction_detail")
    def test_provider_lookup_is_read_only_and_only_reports_manual_candidate(self, lookup):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.REVIEW_REQUIRED,
            idempotency_key="ops-reconcile-0001",
            amount_minor_units=2500,
            currency="AFN",
            failure_code="merchant_transfer_requires_reconciliation",
        )
        PaymentEvent.objects.create(
            attempt=attempt,
            provider=PaymentAttempt.Provider.HESABPAY,
            event_type="payment_failure",
            merchant_reference=str(attempt.id),
            transaction_id="txn-reconcile-001",
            amount_minor_units=2500,
            payload_sha256="a" * 64,
            signature_verified=True,
        )
        lookup.return_value = {
            "hesab_transaction_id": "txn-reconcile-001",
            "to_account_number": "merchant-123",
            "amount": "25.00",
            "status": 1,
        }

        output = StringIO()
        with (
            patch.dict("os.environ", {
                "HESABPAY_SUCCESS_TRANSACTION_STATUS": "1",
                "HESABPAY_RECEIVED_AMOUNT_MATCH_MODE": "checkout_total",
            }),
            override_settings(
                HESABPAY_API_KEY="sandbox-server-key",
                HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-123",
            ),
        ):
            call_command("reconcile_hesabpay_attempts", "--format", "json", stdout=output)

        report = json.loads(output.getvalue())
        self.assertTrue(report["read_only"])
        self.assertEqual(report["automatic_payment_state_changes"], 0)
        self.assertEqual(report["items"][0]["decision"], "candidate_for_manual_confirmation")
        self.assertTrue(report["items"][0]["receiver_account_verified"])
        lookup.assert_called_once_with("txn-reconcile-001")
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.REVIEW_REQUIRED)
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

    @patch("commerce.management.commands.reconcile_hesabpay_attempts.get_transaction_detail")
    def test_provider_lookup_requires_explicit_receiver_amount_policy(self, lookup):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.UNKNOWN,
            idempotency_key="ops-reconcile-amount-policy-001",
            amount_minor_units=2500,
            currency="AFN",
        )
        PaymentEvent.objects.create(
            attempt=attempt,
            provider=PaymentAttempt.Provider.HESABPAY,
            event_type="payment_failure",
            merchant_reference=str(attempt.id),
            transaction_id="txn-reconcile-amount-policy-001",
            amount_minor_units=2500,
            payload_sha256="d" * 64,
            signature_verified=True,
        )
        lookup.return_value = {
            "hesab_transaction_id": "txn-reconcile-amount-policy-001",
            "to_account_number": "merchant-123",
            "amount": "25.00",
            "status": 1,
        }

        output = StringIO()
        with (
            patch.dict("os.environ", {"HESABPAY_SUCCESS_TRANSACTION_STATUS": "1"}),
            override_settings(
                HESABPAY_API_KEY="sandbox-server-key",
                HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-123",
            ),
        ):
            call_command("reconcile_hesabpay_attempts", "--format", "json", stdout=output)

        item = json.loads(output.getvalue())["items"][0]
        self.assertTrue(item["provider_status_verified"])
        self.assertTrue(item["receiver_account_verified"])
        self.assertFalse(item["matches_expected_receiver_amount"])
        self.assertIsNone(item["expected_receiver_amount_minor_units"])
        self.assertEqual(item["decision"], "manual_review_required")
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNKNOWN)
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

    @patch("commerce.management.commands.reconcile_hesabpay_attempts.get_transaction_detail")
    def test_provider_lookup_requires_explicit_matching_success_status(self, lookup):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.UNKNOWN,
            idempotency_key="ops-reconcile-status-001",
            amount_minor_units=2500,
            currency="AFN",
        )
        PaymentEvent.objects.create(
            attempt=attempt,
            provider=PaymentAttempt.Provider.HESABPAY,
            event_type="payment_failure",
            merchant_reference=str(attempt.id),
            transaction_id="txn-reconcile-status-001",
            amount_minor_units=2500,
            payload_sha256="c" * 64,
            signature_verified=True,
        )
        lookup.return_value = {
            "hesab_transaction_id": "txn-reconcile-status-001",
            "to_account_number": "merchant-123",
            "amount": "25.00",
            "status": 0,
        }

        output = StringIO()
        with (
            patch.dict("os.environ", {"HESABPAY_SUCCESS_TRANSACTION_STATUS": "1"}),
            override_settings(
                HESABPAY_API_KEY="sandbox-server-key",
                HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-123",
            ),
        ):
            call_command("reconcile_hesabpay_attempts", "--format", "json", stdout=output)

        item = json.loads(output.getvalue())["items"][0]
        self.assertFalse(item["provider_status_verified"])
        self.assertEqual(item["decision"], "manual_review_required")
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNKNOWN)
        self.assertEqual(self.order.status, Order.Status.AWAITING_PAYMENT)

    @patch("commerce.management.commands.reconcile_hesabpay_attempts.get_transaction_detail")
    def test_provider_lookup_does_not_confirm_amount_or_receiver_mismatch(self, lookup):
        attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider=PaymentAttempt.Provider.HESABPAY,
            status=PaymentAttempt.Status.UNKNOWN,
            idempotency_key="ops-reconcile-0002",
            amount_minor_units=2500,
            currency="AFN",
        )
        PaymentEvent.objects.create(
            attempt=attempt,
            provider=PaymentAttempt.Provider.HESABPAY,
            event_type="payment_failure",
            merchant_reference=str(attempt.id),
            transaction_id="txn-reconcile-002",
            amount_minor_units=2500,
            payload_sha256="b" * 64,
            signature_verified=True,
        )
        lookup.return_value = {
            "hesab_transaction_id": "txn-reconcile-002",
            "to_account_number": "different-account",
            "amount": "24.00",
            "status": 1,
        }

        output = StringIO()
        with override_settings(
            HESABPAY_API_KEY="sandbox-server-key",
            HESABPAY_MERCHANT_ACCOUNT_NUMBER="merchant-123",
        ):
            call_command("reconcile_hesabpay_attempts", "--format", "json", stdout=output)

        item = json.loads(output.getvalue())["items"][0]
        self.assertEqual(item["decision"], "manual_review_required")
        self.assertFalse(item["receiver_account_verified"])
        self.assertFalse(item["matches_expected_receiver_amount"])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNKNOWN)
