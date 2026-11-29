import hashlib
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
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

    def save(self, *args, **kwargs):
        if not self._state.adding:
            existing = type(self).objects.filter(pk=self.pk).values(
                "buyer_id",
                "seller_id",
                "listing_id",
                "item_title",
                "item_kind",
                "unit_price_minor_units",
                "quantity",
                "currency",
                "idempotency_key",
                "created_at",
            ).first()
            if existing:
                update_fields = kwargs.get("update_fields")
                selected_fields = None if update_fields is None else set(update_fields)
                for field_name, old_value in existing.items():
                    model_field = self._meta.get_field(field_name.removesuffix("_id"))
                    if selected_fields is not None and not (
                        field_name in selected_fields or model_field.name in selected_fields
                    ):
                        continue
                    if old_value != getattr(self, field_name):
                        raise ValidationError("Order purchase snapshot fields are immutable.")
        super().save(*args, **kwargs)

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
            models.CheckConstraint(
                condition=models.Q(event_type__in=["payment_success", "payment_failure"]),
                name="payment_event_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    processing_result__in=["accepted", "review_required", "ignored"]
                ),
                name="payment_event_result_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["provider", "event_type", "received_at"],
                name="payment_event_provider_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Payment events are immutable audit records.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Payment events cannot be deleted.")

    def __str__(self):
        return f"{self.provider} {self.event_type} ({self.processing_result})"




class RefundRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved for manual provider processing"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(
        Order, on_delete=models.PROTECT, related_name="refund_request"
    )
    payment_attempt = models.ForeignKey(
        PaymentAttempt, on_delete=models.PROTECT, related_name="refund_requests"
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refund_requests"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name="reviewed_refund_requests"
    )
    amount_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    idempotency_key = models.CharField(max_length=64)
    reason = models.CharField(max_length=500)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.REQUESTED, db_index=True
    )
    review_note = models.CharField(max_length=500, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["requested_by", "idempotency_key"],
                name="uniq_refund_requester_idem_key",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor_units__gt=0),
                name="refund_request_amount_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "requested_at"], name="refund_status_date_idx"),
        ]

    def save(self, *args, **kwargs):
        existing = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if existing:
            immutable_fields = (
                "order_id", "payment_attempt_id", "requested_by_id",
                "amount_minor_units", "currency", "idempotency_key", "reason",
                "requested_at",
            )
            if any(getattr(existing, field) != getattr(self, field) for field in immutable_fields):
                raise ValidationError("Refund request facts are immutable.")
            if (
                existing.status != self.Status.REQUESTED
                or self.status not in {self.Status.APPROVED, self.Status.REJECTED}
                or not self.reviewed_by_id
                or not self.reviewed_at
            ):
                raise ValidationError("Refund requests allow one reviewed decision only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund requests cannot be deleted.")

    def __str__(self):
        return f"Refund request {self.id} ({self.status})"


class RefundReviewEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    refund_request = models.ForeignKey(
        RefundRequest, on_delete=models.PROTECT, related_name="review_events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refund_review_events"
    )
    decision = models.CharField(max_length=16, choices=[
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ])
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(decision__in=["approved", "rejected"]),
                name="refund_review_decision_valid",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Refund review events are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund review events cannot be deleted.")

    def __str__(self):
        return f"{self.decision} refund {self.refund_request_id}"



class LedgerAccount(models.Model):
    class AccountType(models.TextChoices):
        PROVIDER_CLEARING = "provider_clearing", "Provider clearing"
        SELLER_PAYABLE = "seller_payable", "Seller payable"
        PLATFORM_REVENUE = "platform_revenue", "Platform revenue"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account_type = models.CharField(max_length=32, choices=AccountType.choices)
    seller = models.ForeignKey(
        "api.SellerProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_accounts",
    )
    currency = models.CharField(max_length=3)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account_type", "seller", "currency"],
                condition=models.Q(seller__isnull=False),
                name="uniq_ledger_seller_account",
            ),
            models.UniqueConstraint(
                fields=["account_type", "currency"],
                condition=models.Q(seller__isnull=True),
                name="uniq_ledger_platform_account",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(account_type="seller_payable", seller__isnull=False)
                    | (
                        models.Q(
                            account_type__in=["provider_clearing", "platform_revenue"],
                            seller__isnull=True,
                        )
                    )
                ),
                name="ledger_account_owner_matches_type",
            ),
        ]
        indexes = [models.Index(fields=["seller", "currency"], name="ledger_seller_ccy_idx")]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Ledger accounts are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Ledger accounts cannot be deleted.")

    def __str__(self):
        owner = self.seller_id or "platform"
        return f"{self.account_type}:{owner}:{self.currency}"


class LedgerJournal(models.Model):
    class Source(models.TextChoices):
        HESABPAY_PAYMENT = "hesabpay_payment", "HesabPay payment"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(
        Order, on_delete=models.PROTECT, related_name="ledger_journal"
    )
    payment_attempt = models.ForeignKey(
        PaymentAttempt, on_delete=models.PROTECT, related_name="ledger_journals"
    )
    source = models.CharField(max_length=32, choices=Source.choices)
    provider_transaction_id = models.CharField(max_length=128, unique=True)
    gross_minor_units = models.PositiveBigIntegerField()
    platform_fee_minor_units = models.PositiveBigIntegerField(default=0)
    seller_net_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    description = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(gross_minor_units__gt=0),
                name="ledger_journal_gross_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(seller_net_minor_units__gt=0),
                name="ledger_journal_seller_net_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    gross_minor_units=models.F("platform_fee_minor_units")
                    + models.F("seller_net_minor_units")
                ),
                name="ledger_journal_amounts_balance",
            ),
        ]
        indexes = [models.Index(fields=["currency", "created_at"], name="ledger_journal_ccy_date_idx")]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger journals are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger journals cannot be deleted.")

    def __str__(self):
        return f"Ledger journal {self.id} ({self.provider_transaction_id})"


class LedgerEntry(models.Model):
    class Side(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Credit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    journal = models.ForeignKey(
        LedgerJournal, on_delete=models.PROTECT, related_name="entries"
    )
    account = models.ForeignKey(
        LedgerAccount, on_delete=models.PROTECT, related_name="entries"
    )
    side = models.CharField(max_length=8, choices=Side.choices)
    amount_minor_units = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["journal", "account", "side"], name="uniq_ledger_journal_account_side"
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor_units__gt=0),
                name="ledger_entry_amount_positive",
            ),
        ]
        indexes = [models.Index(fields=["account", "created_at"], name="ledger_entry_account_date_idx")]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger entries cannot be deleted.")

    def __str__(self):
        return f"{self.side} {self.amount_minor_units} {self.account.currency}"



class RefundExecution(models.Model):
    class Status(models.TextChoices):
        EXECUTING = "executing", "Executing"
        SUCCEEDED = "succeeded", "Succeeded"
        REJECTED = "rejected", "Rejected"
        UNKNOWN = "unknown", "Outcome unknown; reconciliation required"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    refund_request = models.OneToOneField(
        RefundRequest, on_delete=models.PROTECT, related_name="execution"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="executed_refunds"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.EXECUTING, db_index=True)
    original_transaction_id = models.CharField(max_length=128)
    provider_refund_transaction_id = models.CharField(max_length=128, unique=True, null=True, blank=True)
    amount_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    provider_message = models.CharField(max_length=240, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        existing = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if existing:
            immutable = ("refund_request_id", "actor_id", "original_transaction_id", "amount_minor_units", "currency", "started_at")
            if any(getattr(existing, field) != getattr(self, field) for field in immutable):
                raise ValidationError("Refund execution facts are immutable.")
            allowed = {
                self.Status.EXECUTING: {self.Status.SUCCEEDED, self.Status.REJECTED, self.Status.UNKNOWN},
                self.Status.UNKNOWN: set(),
                self.Status.SUCCEEDED: set(),
                self.Status.REJECTED: set(),
            }
            if self.status != existing.status and self.status not in allowed.get(existing.status, set()):
                raise ValidationError("Invalid refund execution state transition.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund execution records cannot be deleted.")


class RefundExecutionEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    execution = models.ForeignKey(RefundExecution, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refund_execution_events"
    )
    status = models.CharField(max_length=16, choices=RefundExecution.Status.choices)
    message = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Refund execution events are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund execution events cannot be deleted.")


class LedgerReversalJournal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    execution = models.OneToOneField(
        RefundExecution, on_delete=models.PROTECT, related_name="reversal_journal"
    )
    original_journal = models.ForeignKey(
        LedgerJournal, on_delete=models.PROTECT, related_name="reversals"
    )
    provider_refund_transaction_id = models.CharField(max_length=128, unique=True)
    gross_minor_units = models.PositiveBigIntegerField()
    platform_fee_minor_units = models.PositiveBigIntegerField(default=0)
    seller_net_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    description = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(gross_minor_units__gt=0), name="ledger_reversal_gross_positive"),
            models.CheckConstraint(
                condition=models.Q(gross_minor_units=models.F("platform_fee_minor_units") + models.F("seller_net_minor_units")),
                name="ledger_reversal_amounts_balance",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger reversal journals are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger reversal journals cannot be deleted.")


class LedgerReversalEntry(models.Model):
    class Side(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Credit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    journal = models.ForeignKey(LedgerReversalJournal, on_delete=models.PROTECT, related_name="entries")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="reversal_entries")
    side = models.CharField(max_length=8, choices=Side.choices)
    amount_minor_units = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["journal", "account", "side"], name="uniq_ledger_reversal_account_side"),
            models.CheckConstraint(condition=models.Q(amount_minor_units__gt=0), name="ledger_reversal_entry_positive"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger reversal entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger reversal entries cannot be deleted.")


class RefundExecution(models.Model):
    class Status(models.TextChoices):
        EXECUTING = "executing", "Executing"
        SUCCEEDED = "succeeded", "Succeeded"
        REJECTED = "rejected", "Rejected"
        UNKNOWN = "unknown", "Outcome unknown; reconciliation required"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    refund_request = models.OneToOneField(RefundRequest, on_delete=models.PROTECT, related_name="execution")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="executed_refunds")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.EXECUTING, db_index=True)
    original_transaction_id = models.CharField(max_length=128)
    provider_refund_transaction_id = models.CharField(max_length=128, unique=True, null=True, blank=True)
    amount_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    provider_message = models.CharField(max_length=240, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        old = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if old:
            immutable = ("refund_request_id", "actor_id", "original_transaction_id", "amount_minor_units", "currency", "started_at")
            if any(getattr(old, f) != getattr(self, f) for f in immutable):
                raise ValidationError("Refund execution facts are immutable.")
            allowed = {self.Status.EXECUTING: {self.Status.SUCCEEDED, self.Status.REJECTED, self.Status.UNKNOWN}}
            if self.status != old.status and self.status not in allowed.get(old.status, set()):
                raise ValidationError("Invalid refund execution state transition.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund execution records cannot be deleted.")


class RefundExecutionEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    execution = models.ForeignKey(RefundExecution, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refund_execution_events")
    status = models.CharField(max_length=16, choices=RefundExecution.Status.choices)
    message = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Refund execution events are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Refund execution events cannot be deleted.")


class LedgerReversalJournal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    execution = models.OneToOneField(RefundExecution, on_delete=models.PROTECT, related_name="reversal_journal")
    original_journal = models.ForeignKey(LedgerJournal, on_delete=models.PROTECT, related_name="reversals")
    provider_refund_transaction_id = models.CharField(max_length=128, unique=True)
    gross_minor_units = models.PositiveBigIntegerField()
    platform_fee_minor_units = models.PositiveBigIntegerField(default=0)
    seller_net_minor_units = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    description = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(gross_minor_units__gt=0), name="ledger_reversal_gross_positive"),
            models.CheckConstraint(condition=models.Q(gross_minor_units=models.F("platform_fee_minor_units") + models.F("seller_net_minor_units")), name="ledger_reversal_amounts_balance"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger reversal journals are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger reversal journals cannot be deleted.")


class LedgerReversalEntry(models.Model):
    class Side(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Credit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    journal = models.ForeignKey(LedgerReversalJournal, on_delete=models.PROTECT, related_name="entries")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="reversal_entries")
    side = models.CharField(max_length=8, choices=Side.choices)
    amount_minor_units = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["journal", "account", "side"], name="uniq_ledger_reversal_account_side"),
            models.CheckConstraint(condition=models.Q(amount_minor_units__gt=0), name="ledger_reversal_entry_positive"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted ledger reversal entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Posted ledger reversal entries cannot be deleted.")
