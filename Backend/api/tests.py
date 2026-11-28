from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.utils import DatabaseError
from django.test import TestCase
from unittest.mock import patch
from django.utils import timezone
from rest_framework.test import APIClient

from config.settings import parse_allowed_hosts, validate_production_security_settings

from .models import Category, Listing, SellerProfile
from commerce.models import DigitalAsset

User = get_user_model()


class ProductionSecurityConfigurationTests(TestCase):
    def test_allowed_hosts_default_is_local_only_in_debug_mode(self):
        self.assertEqual(parse_allowed_hosts(None, debug=True), ["localhost", "127.0.0.1"])
        self.assertEqual(parse_allowed_hosts(None, debug=False), [])

    def test_allowed_hosts_parser_trims_and_discards_empty_entries(self):
        self.assertEqual(
            parse_allowed_hosts(" api.example.com, , www.example.com ", debug=False),
            ["api.example.com", "www.example.com"],
        )

    def test_debug_mode_allows_local_development_configuration(self):
        validate_production_security_settings(
            debug=True,
            allowed_hosts=[],
            ssl_redirect=False,
            hsts_seconds=0,
        )

    def test_production_rejects_empty_or_wildcard_allowed_hosts(self):
        for hosts in ([], ["*"]):
            with self.subTest(hosts=hosts), self.assertRaisesRegex(RuntimeError, "DJANGO_ALLOWED_HOSTS"):
                validate_production_security_settings(
                    debug=False,
                    allowed_hosts=hosts,
                    ssl_redirect=True,
                    hsts_seconds=31536000,
                )

    def test_production_rejects_disabled_https_redirect(self):
        with self.assertRaisesRegex(RuntimeError, "SECURE_SSL_REDIRECT"):
            validate_production_security_settings(
                debug=False,
                allowed_hosts=["api.example.com"],
                ssl_redirect=False,
                hsts_seconds=31536000,
            )

    def test_production_rejects_disabled_hsts(self):
        with self.assertRaisesRegex(RuntimeError, "SECURE_HSTS_SECONDS"):
            validate_production_security_settings(
                debug=False,
                allowed_hosts=["api.example.com"],
                ssl_redirect=True,
                hsts_seconds=0,
            )

    def test_production_accepts_explicit_host_and_transport_controls(self):
        validate_production_security_settings(
            debug=False,
            allowed_hosts=["api.example.com"],
            ssl_redirect=True,
            hsts_seconds=31536000,
        )


class HealthEndpointTests(TestCase):
    def test_liveness_does_not_require_database_connectivity(self):
        with patch("api.views.connection.cursor", side_effect=AssertionError("database access is not allowed")) as cursor:
            response = APIClient().get("/api/v1/health/live/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        cursor.assert_not_called()

    def test_health_reports_application_and_database_status(self):
        response = APIClient().get("/api/v1/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})

    def test_health_returns_service_unavailable_without_leaking_database_errors(self):
        with patch(
            "api.views.connection.cursor",
            side_effect=DatabaseError("sensitive database connection detail"),
        ):
            response = APIClient().get("/api/v1/health/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"status": "unhealthy", "database": "unavailable"},
        )
        self.assertNotIn("sensitive", response.content.decode())


class IdentityAndMarketplaceTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Design", slug="design")

    def create_user(self, email):
        user = User.objects.create_user(username=email, email=email, password="Safe-Unique-Password-91!")
        profile = SellerProfile.objects.create(user=user, display_name=email.split("@")[0])
        return user, profile

    def listing_payload(self, title="Interface kit"):
        return {
            "title": title,
            "summary": "A carefully prepared digital asset.",
            "description": "Detailed listing description for a digital product.",
            "kind": Listing.Kind.DIGITAL_PRODUCT,
            "price_minor_units": 2500,
            "currency": "USD",
            "category": self.category.id,
        }

    def test_registration_creates_account_and_unapproved_seller_profile(self):
        response = self.client.post("/api/v1/auth/register/", {
            "email": "creator@example.com",
            "password": "Unique-Long-Passphrase-47!",
            "display_name": "Creator Studio",
        }, format="json")

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email="creator@example.com")
        self.assertTrue(user.check_password("Unique-Long-Passphrase-47!"))
        self.assertFalse(user.seller_profile.is_approved)

    def test_registration_rejects_duplicate_email_case_insensitively(self):
        self.create_user("existing@example.com")
        response = self.client.post("/api/v1/auth/register/", {
            "email": "EXISTING@example.com",
            "password": "Unique-Long-Passphrase-47!",
            "display_name": "Another Creator",
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_login_issues_jwt_and_me_requires_authentication(self):
        self.create_user("login@example.com")
        response = self.client.post("/api/v1/auth/token/", {
            "email": "login@example.com",
            "password": "Safe-Unique-Password-91!",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["email"], "login@example.com")

    def test_refresh_token_rotation_blacklists_the_previous_token(self):
        self.create_user("rotation@example.com")
        pair = self.client.post("/api/v1/auth/token/", {
            "email": "rotation@example.com",
            "password": "Safe-Unique-Password-91!",
        }, format="json")
        self.assertEqual(pair.status_code, 200)

        rotated = self.client.post("/api/v1/auth/token/refresh/", {
            "refresh": pair.data["refresh"],
        }, format="json")
        self.assertEqual(rotated.status_code, 200)
        self.assertIn("refresh", rotated.data)

        reused = self.client.post("/api/v1/auth/token/refresh/", {
            "refresh": pair.data["refresh"],
        }, format="json")
        self.assertEqual(reused.status_code, 401)

    def test_seller_cannot_self_approve_profile(self):
        user, profile = self.create_user("seller@example.com")
        self.client.force_authenticate(user=user)
        response = self.client.patch("/api/v1/seller/profile/", {
            "display_name": "Updated Studio",
            "is_approved": True,
        }, format="json")
        self.assertEqual(response.status_code, 200)
        profile.refresh_from_db()
        self.assertFalse(profile.is_approved)
        self.assertEqual(profile.display_name, "Updated Studio")

    def test_listing_starts_as_draft_and_is_hidden_from_anonymous_catalog(self):
        user, _ = self.create_user("author@example.com")
        self.client.force_authenticate(user=user)
        response = self.client.post("/api/v1/listings/", self.listing_payload(), format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], Listing.Status.DRAFT)
        self.client.force_authenticate(user=None)
        public_list = self.client.get("/api/v1/listings/")
        self.assertEqual(public_list.status_code, 200)
        self.assertEqual(public_list.data["count"], 0)

    def test_unapproved_seller_cannot_submit_listing_for_review(self):
        user, _ = self.create_user("pending@example.com")
        self.client.force_authenticate(user=user)
        created = self.client.post("/api/v1/listings/", self.listing_payload(), format="json")
        response = self.client.post(f"/api/v1/listings/{created.data['id']}/submit/")
        self.assertEqual(response.status_code, 403)

    def test_approved_seller_can_submit_listing_for_review(self):
        user, profile = self.create_user("approved@example.com")
        profile.is_approved = True
        profile.save(update_fields=["is_approved"])
        self.client.force_authenticate(user=user)
        created = self.client.post("/api/v1/listings/", self.listing_payload(), format="json")
        listing = Listing.objects.get(id=created.data["id"])
        DigitalAsset.objects.create(
            listing=listing,
            uploaded_by=user,
            file=SimpleUploadedFile("clean.zip", b"clean scanned payload"),
            original_filename="clean.zip",
            size_bytes=len(b"clean scanned payload"),
            scan_status=DigitalAsset.ScanStatus.READY,
        )
        response = self.client.post(f"/api/v1/listings/{created.data['id']}/submit/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], Listing.Status.PENDING_REVIEW)

    def test_seller_cannot_access_another_sellers_draft(self):
        _, owner_profile = self.create_user("owner@example.com")
        other_user, _ = self.create_user("other@example.com")
        listing = Listing.objects.create(
            seller=owner_profile,
            category=self.category,
            title="Private draft",
            summary="Not public",
            description="This draft must remain private.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=100,
            currency="USD",
        )
        self.client.force_authenticate(user=other_user)
        response = self.client.get(f"/api/v1/listings/{listing.id}/")
        self.assertEqual(response.status_code, 404)

    def test_client_cannot_set_seller_or_published_status(self):
        user, _ = self.create_user("tamper@example.com")
        other_user, other_profile = self.create_user("target@example.com")
        self.client.force_authenticate(user=user)
        payload = self.listing_payload()
        payload.update({"status": "published", "seller": other_profile.id})
        response = self.client.post("/api/v1/listings/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], Listing.Status.DRAFT)
        listing = Listing.objects.get(id=response.data["id"])
        self.assertEqual(listing.seller.user_id, user.id)

    def test_public_catalog_hides_listings_when_seller_is_suspended(self):
        _, profile = self.create_user("visible-seller@example.com")
        profile.is_approved = True
        profile.save(update_fields=["is_approved"])
        listing = Listing.objects.create(
            seller=profile,
            category=self.category,
            title="Public template",
            summary="A published template.",
            description="A published digital template.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=500,
            currency="USD",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.client.force_authenticate(user=None)
        visible = self.client.get("/api/v1/listings/")
        self.assertEqual(visible.data["count"], 1)

        profile.is_approved = False
        profile.save(update_fields=["is_approved"])
        hidden = self.client.get("/api/v1/listings/")
        self.assertEqual(hidden.data["count"], 0)
        self.assertEqual(listing.status, Listing.Status.PUBLISHED)

    def test_category_filter_is_applied_by_the_api(self):
        user, profile = self.create_user("catalog-seller@example.com")
        profile.is_approved = True
        profile.save(update_fields=["is_approved"])
        second_category = Category.objects.create(name="Education", slug="education")
        for category, title in [
            (self.category, "Design asset"),
            (second_category, "Learning guide"),
        ]:
            Listing.objects.create(
                seller=profile,
                category=category,
                title=title,
                summary="A published offer.",
                description="A published digital offer.",
                kind=Listing.Kind.DIGITAL_PRODUCT,
                price_minor_units=700,
                currency="USD",
                status=Listing.Status.PUBLISHED,
                published_at=timezone.now(),
            )
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/api/v1/listings/?category={self.category.id}")
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["title"], "Design asset")

    def test_seller_cannot_delete_published_listing(self):
        user, profile = self.create_user("published-owner@example.com")
        listing = Listing.objects.create(
            seller=profile,
            category=self.category,
            title="Published listing",
            summary="Cannot be deleted directly.",
            description="Published listings must be archived.",
            kind=Listing.Kind.DIGITAL_PRODUCT,
            price_minor_units=900,
            currency="USD",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.client.force_authenticate(user=user)
        response = self.client.delete(f"/api/v1/listings/{listing.id}/")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Listing.objects.filter(id=listing.id).exists())

    def test_seller_can_archive_own_published_listing(self):
        user, profile = self.create_user("archive-owner@example.com")
        listing = Listing.objects.create(
            seller=profile,
            category=self.category,
            title="Archive this listing",
            summary="Seller can archive their offer.",
            description="This listing is no longer available.",
            kind=Listing.Kind.PROFESSIONAL_SERVICE,
            price_minor_units=1200,
            currency="USD",
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
        )
        self.client.force_authenticate(user=user)
        response = self.client.post(f"/api/v1/listings/{listing.id}/archive/")
        self.assertEqual(response.status_code, 200)
        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ARCHIVED)


    def test_approved_digital_product_cannot_submit_without_scanned_asset(self):
        user, profile = self.create_user("missing-asset@example.com")
        profile.is_approved = True
        profile.save(update_fields=["is_approved"])
        self.client.force_authenticate(user=user)
        created = self.client.post("/api/v1/listings/", self.listing_payload(), format="json")
        response = self.client.post(f"/api/v1/listings/{created.data['id']}/submit/")
        self.assertEqual(response.status_code, 400)
        listing = Listing.objects.get(id=created.data["id"])
        self.assertEqual(listing.status, Listing.Status.DRAFT)


    def test_mine_filter_returns_only_authenticated_sellers_own_listings(self):
        owner, owner_profile = self.create_user("mine-owner@example.com")
        other, other_profile = self.create_user("mine-other@example.com")
        own_listing = Listing.objects.create(
            seller=owner_profile, category=self.category, title="My draft",
            summary="Owned listing", description="Private seller draft",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=900, currency="USD",
        )
        Listing.objects.create(
            seller=other_profile, category=self.category, title="Other draft",
            summary="Another seller listing", description="Not owned by current user",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=1200, currency="USD",
        )

        self.client.force_authenticate(user=owner)
        own = self.client.get("/api/v1/listings/?mine=true")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.data["count"], 1)
        self.assertEqual(own.data["results"][0]["id"], own_listing.id)

        self.client.force_authenticate(user=other)
        other_result = self.client.get("/api/v1/listings/?mine=true")
        self.assertEqual(other_result.data["count"], 1)
        self.assertEqual(other_result.data["results"][0]["title"], "Other draft")

        self.client.force_authenticate(user=None)
        anonymous = self.client.get("/api/v1/listings/?mine=true")
        self.assertEqual(anonymous.status_code, 200)
        self.assertEqual(anonymous.data["count"], 0)

        invalid = self.client.get("/api/v1/listings/?mine=yes")
        self.assertEqual(invalid.status_code, 400)
