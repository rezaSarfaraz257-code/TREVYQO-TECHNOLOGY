import hashlib
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from commerce.assets import MAX_DOWNLOADS_PER_ORDER_ASSET
from commerce.models import AssetDownload, DigitalAsset, Order

User = get_user_model()


class DigitalDeliveryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = DigitalAsset._meta.get_field("file").storage
        self.original_location = self.storage._backend._location
        self.storage._backend._location = self.temp_dir.name
        self.storage._backend.__dict__.pop("location", None)

        self.category = Category.objects.create(name="Delivery", slug="delivery")
        self.seller_user = User.objects.create_user(
            username="asset-seller@example.com", email="asset-seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Asset Seller", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="asset-buyer@example.com", email="asset-buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.stranger = User.objects.create_user(
            username="asset-stranger@example.com", email="asset-stranger@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.listing = Listing.objects.create(
            seller=self.seller, category=self.category, title="Source bundle",
            summary="A downloadable source bundle.", description="A source bundle for buyers.",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=2500, currency="USD",
            status=Listing.Status.DRAFT,
        )

    def tearDown(self):
        self.storage._backend._location = self.original_location
        self.storage._backend.__dict__.pop("location", None)
        self.temp_dir.cleanup()

    def upload(self, filename="bundle.zip", content=b"safe test payload"):
        self.client.force_authenticate(user=self.seller_user)
        return self.client.post(
            f"/api/v1/listings/{self.listing.id}/assets/",
            {"file": SimpleUploadedFile(filename, content, content_type="application/octet-stream")},
            format="multipart",
        )

    def create_order(self):
        self.client.force_authenticate(user=self.buyer)
        self.listing.status = Listing.Status.PUBLISHED
        self.listing.published_at = timezone.now()
        self.listing.save(update_fields=["status", "published_at"])
        response = self.client.post(
            "/api/v1/orders/",
            {"listing_id": self.listing.id},
            format="json",
            HTTP_IDEMPOTENCY_KEY="delivery-order-0001",
        )
        self.assertEqual(response.status_code, 201)
        return Order.objects.get(id=response.data["id"])

    def test_upload_is_private_hashed_and_quarantined_until_scan(self):
        payload = b"private digital asset"
        response = self.upload(content=payload)
        self.assertEqual(response.status_code, 201)
        asset = DigitalAsset.objects.get(id=response.data["id"])
        self.assertEqual(asset.scan_status, DigitalAsset.ScanStatus.PENDING)
        self.assertEqual(asset.sha256, hashlib.sha256(payload).hexdigest())
        self.assertEqual(asset.size_bytes, len(payload))
        self.assertNotIn("file", response.data)
        self.assertNotIn("url", response.data)
        with self.assertRaises(ValueError):
            _ = asset.file.url
        self.assertTrue(os.path.isfile(asset.file.path))
        self.assertNotIn("staticfiles", asset.file.path)

    def test_executable_and_active_content_extensions_are_rejected(self):
        for filename in ("payload.exe", "script.js", "page.html", "image.svg"):
            with self.subTest(filename=filename):
                response = self.upload(filename=filename)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(DigitalAsset.objects.count(), 0)

    def test_only_listing_owner_can_upload(self):
        self.client.force_authenticate(user=self.stranger)
        response = self.client.post(
            f"/api/v1/listings/{self.listing.id}/assets/",
            {"file": SimpleUploadedFile("bundle.zip", b"payload")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 404)

    def test_assets_cannot_be_uploaded_to_service_or_published_listing(self):
        service = Listing.objects.create(
            seller=self.seller, category=self.category, title="Consulting",
            summary="Professional service.", description="A consulting service.",
            kind=Listing.Kind.PROFESSIONAL_SERVICE, price_minor_units=2500, currency="USD",
        )
        self.client.force_authenticate(user=self.seller_user)
        upload = SimpleUploadedFile("bundle.zip", b"payload")
        response = self.client.post(
            f"/api/v1/listings/{service.id}/assets/", {"file": upload}, format="multipart"
        )
        self.assertEqual(response.status_code, 400)

        self.listing.status = Listing.Status.PUBLISHED
        self.listing.save(update_fields=["status"])
        response = self.client.post(
            f"/api/v1/listings/{self.listing.id}/assets/",
            {"file": SimpleUploadedFile("bundle.zip", b"payload")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 409)

    def test_upload_requires_approved_seller(self):
        self.seller.is_approved = False
        self.seller.save(update_fields=["is_approved"])
        response = self.upload()
        self.assertEqual(response.status_code, 403)

    def test_unpaid_order_cannot_list_or_download_assets(self):
        response = self.upload()
        asset = DigitalAsset.objects.get(id=response.data["id"])
        asset.scan_status = DigitalAsset.ScanStatus.READY
        asset.save(update_fields=["scan_status"])
        order = self.create_order()

        listing = self.client.get(f"/api/v1/orders/{order.id}/assets/")
        download = self.client.get(
            f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
        )
        self.assertEqual(listing.status_code, 404)
        self.assertEqual(download.status_code, 404)
        self.assertEqual(AssetDownload.objects.count(), 0)

    def test_paid_buyer_can_download_clean_asset_with_private_headers(self):
        response = self.upload(content=b"buyer-only bytes")
        asset = DigitalAsset.objects.get(id=response.data["id"])
        asset.scan_status = DigitalAsset.ScanStatus.READY
        asset.save(update_fields=["scan_status"])
        order = self.create_order()
        order.status = Order.Status.PAID
        order.save(update_fields=["status"])

        self.client.force_authenticate(user=self.buyer)
        download = self.client.get(
            f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), b"buyer-only bytes")
        self.assertEqual(download["Content-Type"], "application/octet-stream")
        self.assertEqual(download["Cache-Control"], "private, no-store, max-age=0")
        self.assertEqual(download["X-Content-Type-Options"], "nosniff")
        self.assertEqual(AssetDownload.objects.count(), 1)

    def test_seller_and_unrelated_users_cannot_download_buyer_assets(self):
        response = self.upload()
        asset = DigitalAsset.objects.get(id=response.data["id"])
        asset.scan_status = DigitalAsset.ScanStatus.READY
        asset.save(update_fields=["scan_status"])
        order = self.create_order()
        order.status = Order.Status.PAID
        order.save(update_fields=["status"])

        for user in (self.seller_user, self.stranger):
            self.client.force_authenticate(user=user)
            denied = self.client.get(
                f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
            )
            self.assertEqual(denied.status_code, 404)

    def test_pending_or_rejected_asset_never_downloads_even_for_paid_buyer(self):
        response = self.upload()
        asset = DigitalAsset.objects.get(id=response.data["id"])
        order = self.create_order()
        order.status = Order.Status.PAID
        order.save(update_fields=["status"])

        self.client.force_authenticate(user=self.buyer)
        denied = self.client.get(
            f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
        )
        self.assertEqual(denied.status_code, 404)
        asset.scan_status = DigitalAsset.ScanStatus.REJECTED
        asset.save(update_fields=["scan_status"])
        denied = self.client.get(
            f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
        )
        self.assertEqual(denied.status_code, 404)

    def test_download_limit_is_enforced(self):
        response = self.upload(content=b"limited downloads")
        asset = DigitalAsset.objects.get(id=response.data["id"])
        asset.scan_status = DigitalAsset.ScanStatus.READY
        asset.save(update_fields=["scan_status"])
        order = self.create_order()
        order.status = Order.Status.PAID
        order.save(update_fields=["status"])
        AssetDownload.objects.bulk_create([
            AssetDownload(order=order, asset=asset, buyer=self.buyer)
            for _ in range(MAX_DOWNLOADS_PER_ORDER_ASSET)
        ])

        self.client.force_authenticate(user=self.buyer)
        denied = self.client.get(
            f"/api/v1/orders/{order.id}/assets/{asset.id}/download/"
        )
        self.assertEqual(denied.status_code, 429)

    def test_seller_can_remove_draft_asset_with_json_request(self):
        uploaded = self.upload(content=b"remove me")
        self.assertEqual(uploaded.status_code, 201)
        asset = DigitalAsset.objects.get(id=uploaded.data["id"])

        self.client.force_authenticate(user=self.seller_user)
        response = self.client.delete(
            f"/api/v1/listings/{self.listing.id}/assets/",
            {"asset_id": str(asset.id)},
            format="json",
        )

        self.assertEqual(response.status_code, 204)
        asset.refresh_from_db()
        self.assertFalse(asset.is_active)
        self.assertFalse(
            DigitalAsset.objects.filter(id=asset.id, is_active=True).exists()
        )


    @patch("commerce.management.commands.scan_digital_assets.subprocess.run")
    def test_scanner_marks_clean_assets_ready_and_infected_assets_rejected(self, run):
        response = self.upload(content=b"scan me")
        asset = DigitalAsset.objects.get(id=response.data["id"])
        run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        call_command("scan_digital_assets", stdout=None)
        asset.refresh_from_db()
        self.assertEqual(asset.scan_status, DigitalAsset.ScanStatus.READY)

        asset.scan_status = DigitalAsset.ScanStatus.PENDING
        asset.is_active = True
        asset.save(update_fields=["scan_status", "is_active"])
        run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="FOUND")
        call_command("scan_digital_assets", stdout=None)
        asset.refresh_from_db()
        self.assertEqual(asset.scan_status, DigitalAsset.ScanStatus.REJECTED)
        self.assertFalse(asset.is_active)

    @patch("commerce.management.commands.scan_digital_assets.subprocess.run")
    def test_scanner_failure_leaves_asset_pending(self, run):
        response = self.upload()
        asset = DigitalAsset.objects.get(id=response.data["id"])
        run.return_value = SimpleNamespace(returncode=2, stdout="", stderr="scanner error")
        call_command("scan_digital_assets", stdout=None)
        asset.refresh_from_db()
        self.assertEqual(asset.scan_status, DigitalAsset.ScanStatus.PENDING)
        self.assertTrue(asset.is_active)


    @patch("commerce.management.commands.scan_digital_assets.subprocess.run")
    def test_scanner_rejects_asset_when_stored_bytes_do_not_match_sha256(self, run):
        response = self.upload(content=b"original content")
        asset = DigitalAsset.objects.get(id=response.data["id"])
        asset.sha256 = "0" * 64
        asset.save(update_fields=["sha256"])

        call_command("scan_digital_assets", stdout=None)

        asset.refresh_from_db()
        self.assertEqual(asset.scan_status, DigitalAsset.ScanStatus.REJECTED)
        self.assertFalse(asset.is_active)
        run.assert_not_called()
