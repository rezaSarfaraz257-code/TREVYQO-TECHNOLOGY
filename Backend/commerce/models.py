import hashlib
import uuid

from django.conf import settings
from django.db import models

from .assets import private_asset_upload_path
from .storage import PrivateAssetStorage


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
    listing = models.ForeignKey("api.Listing", on_delete=models.PROTECT, related_name="orders")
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
                condition=models.Q(quantity=1), name="order_single_listing_quantity"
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


class DigitalAsset(models.Model):
    class ScanStatus(models.TextChoices):
        PENDING = "pending_scan", "Pending scan"
        SCANNING = "scanning", "Scanning"
        READY = "ready", "Ready"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        "api.Listing", on_delete=models.PROTECT, related_name="digital_assets"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="uploaded_digital_assets"
    )
    file = models.FileField(
        storage=PrivateAssetStorage(), upload_to=private_asset_upload_path, max_length=255
    )
    original_filename = models.CharField(max_length=180)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, editable=False)
    scan_status = models.CharField(
        max_length=20, choices=ScanStatus.choices, default=ScanStatus.PENDING, db_index=True
    )
    scan_started_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["listing", "scan_status"], name="asset_listing_scan_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(size_bytes__gt=0), name="asset_size_positive"
            ),
        ]

    def save(self, *args, **kwargs):
        if self.file and not self.sha256:
            digest = hashlib.sha256()
            position = self.file.tell() if hasattr(self.file, "tell") else 0
            for chunk in self.file.chunks():
                digest.update(chunk)
            self.sha256 = digest.hexdigest()
            self.size_bytes = self.file.size
            if hasattr(self.file, "seek"):
                self.file.seek(position)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.original_filename} ({self.scan_status})"


class AssetDownload(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="asset_downloads")
    asset = models.ForeignKey(
        DigitalAsset, on_delete=models.PROTECT, related_name="download_events"
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="asset_download_events"
    )
    downloaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-downloaded_at"]
        indexes = [
            models.Index(
                fields=["order", "asset", "downloaded_at"], name="asset_dl_order_idx"
            ),
        ]


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        INITIALIZING = "initializing", "Initializing"
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"
        UNKNOWN = "unknown", "Unknown outcome"
        REVIEW_REQUIRED = "review_required", "Review required"

    class Provider(models.TextChoices):
        HESABPAY = "hesabpay", "HesabPay"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, related_name="payment_attempts"
    )
    provider = models.CharField(
        max_length=24, choices=Provider.choices, default=Provider.HESABPAY
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.INITIALIZING, db_index=True
    )
    idempotency_key = models.CharField(max_length=64)
    amount_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    provider_session_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    checkout_url = models.URLField(max_length=2048, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    provider_transaction_id = models.CharField(
        max_length=128, unique=True, null=True, blank=True
    )
    failure_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "idempotency_key"],
                name="uniq_payment_order_idem_key",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor_units__gt=0),
                name="payment_attempt_amount_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["order", "status", "created_at"], name="payment_order_status_idx"
            ),
        ]

    def __str__(self):
        return f"Payment {self.id} ({self.status})"


class PaymentEvent(models.Model):
    class ProcessingResult(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        REVIEW_REQUIRED = "review_required", "Review required"
        IGNORED = "ignored", "Ignored"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attempt = models.ForeignKey(
        PaymentAttempt, on_delete=models.PROTECT, related_name="webhook_events"
    )
    provider = models.CharField(max_length=24, default=PaymentAttempt.Provider.HESABPAY)
    event_type = models.CharField(max_length=32)
    merchant_reference = models.CharField(max_length=64)
    transaction_id = models.CharField(max_length=128, null=True, blank=True)
    session_id = models.CharField(max_length=64, null=True, blank=True)
    amount_minor_units = models.PositiveBigIntegerField(null=True, blank=True)
    failure_stage = models.CharField(max_length=64, blank=True)
    payload_sha256 = models.CharField(max_length=64)
    signature_verified = models.BooleanField(default=False)
    processing_result = models.CharField(
        max_length=24, choices=ProcessingResult.choices, default=ProcessingResult.ACCEPTED
    )
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "transaction_id"],
                condition=models.Q(transaction_id__isnull=False),
                name="uniq_payment_event_transaction",
            ),
            models.UniqueConstraint(
                fields=["provider", "session_id", "event_type"],
                condition=models.Q(transaction_id__isnull=True, session_id__isnull=False),
                name="uniq_payment_event_session_type",
            ),
        ]
        indexes = [
            models.Index(
                fields=["provider", "event_type", "received_at"],
                name="payment_event_provider_idx",
            ),
        ]

    def __str__(self):
        return f"{self.provider} {self.event_type} ({self.processing_result})"
