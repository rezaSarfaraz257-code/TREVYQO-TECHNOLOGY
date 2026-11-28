import uuid

from django.conf import settings
from django.db import models


class Order(models.Model):
    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"
        FULFILLED = "fulfilled", "Fulfilled"
        REFUNDED = "refunded", "Refunded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="marketplace_orders"
    )
    seller = models.ForeignKey(
        "api.SellerProfile", on_delete=models.PROTECT, related_name="received_orders"
    )
    listing = models.ForeignKey(
        "api.Listing", on_delete=models.PROTECT, related_name="orders"
    )
    # Immutable commercial snapshot: later listing edits cannot change an existing order.
    item_title = models.CharField(max_length=120)
    item_kind = models.CharField(max_length=32)
    unit_price_minor_units = models.PositiveBigIntegerField()
    quantity = models.PositiveSmallIntegerField(default=1)
    currency = models.CharField(max_length=3)
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.AWAITING_PAYMENT, db_index=True
    )
    idempotency_key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["buyer", "idempotency_key"], name="uniq_order_buyer_idem_key"
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price_minor_units__gt=0),
                name="order_unit_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity=1),
                name="order_single_listing_quantity",
            ),
        ]
        indexes = [
            models.Index(fields=["buyer", "status", "created_at"], name="order_buyer_status_idx"),
            models.Index(fields=["seller", "status", "created_at"], name="order_seller_status_idx"),
        ]

    @property
    def total_minor_units(self):
        return self.unit_price_minor_units * self.quantity

    def __str__(self):
        return f"Order {self.id} ({self.status})"
