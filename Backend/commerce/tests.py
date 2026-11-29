from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from .models import Order

User = get_user_model()


class CommerceOrderTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Commerce", slug="commerce")
        self.seller_user = User.objects.create_user(
            username="seller@example.com", email="seller@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.seller = SellerProfile.objects.create(
            user=self.seller_user, display_name="Seller Studio", is_approved=True
        )
        self.buyer = User.objects.create_user(
            username="buyer@example.com", email="buyer@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.listing = Listing.objects.create(
            seller=self.seller, category=self.category, title="Design system",
            summary="Reusable design components.", description="A complete design system.",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=2599, currency="USD",
            status=Listing.Status.PUBLISHED, published_at=timezone.now(),
        )
        self.client.force_authenticate(user=self.buyer)

    def create_order(self, key="checkout-0001", listing_id=None):
        return self.client.post(
            "/api/v1/orders/",
            {"listing_id": listing_id or self.listing.id},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_checkout_creates_order_with_immutable_price_snapshot(self):
        response = self.create_order()
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(id=response.data["id"])
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(order.unit_price_minor_units, 2599)
        self.assertEqual(order.currency, "USD")

        self.listing.price_minor_units = 9999
        self.listing.title = "Updated title"
        self.listing.save()
        order.refresh_from_db()
        self.assertEqual(order.unit_price_minor_units, 2599)
        self.assertEqual(order.item_title, "Design system")

    def test_order_purchase_snapshot_cannot_be_changed_through_model_save(self):
        response = self.create_order(key="immutable-snapshot-01")
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(id=response.data["id"])
        order.unit_price_minor_units = 1
        with self.assertRaises(ValidationError):
            order.save(update_fields=["unit_price_minor_units"])
        order.refresh_from_db()
        self.assertEqual(order.unit_price_minor_units, 2599)

    def test_unpersisted_in_memory_snapshot_change_does_not_block_status_update(self):
        response = self.create_order(key="immutable-status-only-01")
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(id=response.data["id"])
        order.unit_price_minor_units = 1
        order.status = Order.Status.CANCELLED
        order.save(update_fields=["status"])
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(order.unit_price_minor_units, 2599)

    def test_database_rejects_direct_order_snapshot_mutation(self):
        response = self.create_order(key="immutable-sql-snapshot-01")
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(id=response.data["id"])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE commerce_order SET unit_price_minor_units = 1 WHERE id = %s",
                        [str(order.pk)],
                    )
        order.refresh_from_db()
        self.assertEqual(order.unit_price_minor_units, 2599)

    def test_idempotent_retry_returns_the_original_order(self):
        first = self.create_order(key="retry-checkout-01")
        second = self.create_order(key="retry-checkout-01")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Order.objects.count(), 1)

    def test_idempotency_key_cannot_be_reused_for_another_listing(self):
        second_listing = Listing.objects.create(
            seller=self.seller, category=self.category, title="Another asset",
            summary="Another reusable asset.", description="Another detailed description.",
            kind=Listing.Kind.DIGITAL_PRODUCT, price_minor_units=1200, currency="USD",
            status=Listing.Status.PUBLISHED, published_at=timezone.now(),
        )
        self.create_order(key="idempotency-conflict")
        conflict = self.create_order(key="idempotency-conflict", listing_id=second_listing.id)
        self.assertEqual(conflict.status_code, 409)

    def test_unapproved_or_unpublished_listing_cannot_be_ordered(self):
        self.listing.status = Listing.Status.DRAFT
        self.listing.save()
        response = self.create_order()
        self.assertEqual(response.status_code, 404)

    def test_seller_cannot_buy_own_listing(self):
        self.client.force_authenticate(user=self.seller_user)
        response = self.create_order(key="own-listing-0001")
        self.assertEqual(response.status_code, 400)

    def test_order_list_is_limited_to_buyer_or_seller(self):
        self.create_order()
        listed = self.client.get("/api/v1/orders/")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.data["count"], 1)

        self.client.force_authenticate(user=self.seller_user)
        seller_orders = self.client.get("/api/v1/orders/")
        self.assertEqual(seller_orders.status_code, 200)
        self.assertEqual(seller_orders.data["count"], 1)

        stranger = User.objects.create_user(
            username="stranger@example.com", email="stranger@example.com",
            password="Safe-Unique-Password-91!",
        )
        self.client.force_authenticate(user=stranger)
        self.assertEqual(self.client.get("/api/v1/orders/").data["count"], 0)

    def test_only_buyer_can_cancel_unpaid_order(self):
        created = self.create_order(key="cancel-order-001")
        order_id = created.data["id"]
        self.client.force_authenticate(user=self.seller_user)
        denied = self.client.post(f"/api/v1/orders/{order_id}/cancel/")
        self.assertEqual(denied.status_code, 404)

        self.client.force_authenticate(user=self.buyer)
        cancelled = self.client.post(f"/api/v1/orders/{order_id}/cancel/")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.data["status"], Order.Status.CANCELLED)

    def test_client_cannot_mark_order_paid(self):
        created = self.create_order(key="never-trust-client")
        order_id = created.data["id"]
        response = self.client.patch(
            f"/api/v1/orders/{order_id}/",
            {"status": "paid"},
            format="json",
        )
        self.assertEqual(response.status_code, 405)
        self.assertEqual(Order.objects.get(id=order_id).status, Order.Status.AWAITING_PAYMENT)

    def test_idempotency_key_is_required(self):
        response = self.client.post(
            "/api/v1/orders/", {"listing_id": self.listing.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_order_history_supports_validated_status_filter_and_pagination(self):
        self.create_order(key="status-filter-001")
        matching = self.client.get("/api/v1/orders/?status=awaiting_payment")
        self.assertEqual(matching.status_code, 200)
        self.assertEqual(matching.data["count"], 1)
        self.assertEqual(matching.data["results"][0]["status"], Order.Status.AWAITING_PAYMENT)

        invalid = self.client.get("/api/v1/orders/?status=not-a-state")
        self.assertEqual(invalid.status_code, 400)


    def test_order_history_can_be_scoped_to_buyer_or_seller_role(self):
        self.create_order(key="role-filter-0001")

        buyer_orders = self.client.get("/api/v1/orders/?role=buyer")
        self.assertEqual(buyer_orders.status_code, 200)
        self.assertEqual(buyer_orders.data["count"], 1)

        seller_orders = self.client.get("/api/v1/orders/?role=seller")
        self.assertEqual(seller_orders.status_code, 200)
        self.assertEqual(seller_orders.data["count"], 0)

        self.client.force_authenticate(user=self.seller_user)
        seller_view = self.client.get("/api/v1/orders/?role=seller")
        self.assertEqual(seller_view.status_code, 200)
        self.assertEqual(seller_view.data["count"], 1)

        invalid = self.client.get("/api/v1/orders/?role=unknown")
        self.assertEqual(invalid.status_code, 400)
