import hashlib
import uuid

from django.conf import settings
from django.db import models

from .assets import private_asset_upload_path
from .storage import PrivateAssetStorage

undefined


class DigitalAsset(models.Model):
    class ScanStatus(models.TextChoices):
        PENDING = "pending_scan", "Pending scan"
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
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["listing", "scan_status"], name="asset_listing_scan_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(size_bytes__gt=0), name="asset_size_positive"),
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
            models.Index(fields=["order", "asset", "downloaded_at"], name="asset_dl_order_idx"),
        ]
