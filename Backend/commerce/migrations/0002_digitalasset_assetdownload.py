import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import commerce.assets
import commerce.storage


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0001_initial"),
        ("api", "0002_seed_categories"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DigitalAsset",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("file", models.FileField(max_length=255, storage=commerce.storage.PrivateAssetStorage(), upload_to=commerce.assets.private_asset_upload_path)),
                ("original_filename", models.CharField(max_length=180)),
                ("size_bytes", models.PositiveBigIntegerField()),
                ("sha256", models.CharField(editable=False, max_length=64)),
                ("scan_status", models.CharField(choices=[("pending_scan", "Pending scan"), ("ready", "Ready"), ("rejected", "Rejected")], db_index=True, default="pending_scan", max_length=20)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("listing", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="digital_assets", to="api.listing")),
                ("uploaded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="uploaded_digital_assets", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="digitalasset",
            constraint=models.CheckConstraint(condition=models.Q(("size_bytes__gt", 0)), name="asset_size_positive"),
        ),
        migrations.AddIndex(
            model_name="digitalasset",
            index=models.Index(fields=["listing", "scan_status"], name="asset_listing_scan_idx"),
        ),
        migrations.CreateModel(
            name="AssetDownload",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("downloaded_at", models.DateTimeField(auto_now_add=True)),
                ("asset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="download_events", to="commerce.digitalasset")),
                ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="asset_download_events", to=settings.AUTH_USER_MODEL)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="asset_downloads", to="commerce.order")),
            ],
            options={"ordering": ["-downloaded_at"]},
        ),
        migrations.AddIndex(
            model_name="assetdownload",
            index=models.Index(fields=["order", "asset", "downloaded_at"], name="asset_dl_order_idx"),
        ),
    ]
