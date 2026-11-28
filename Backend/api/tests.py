from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Category, Listing, SellerProfile

User = get_user_model()


class HealthEndpointTests(TestCase):
    def test_health_reports_application_and_database_status(self):
        response = APIClient().get("/api/v1/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})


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
            "username": "login@example.com",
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
            "username": "rotation@example.com",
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
