import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("api", "0002_seed_categories"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Order",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("item_title", models.CharField(max_length=120)),
                ("item_kind", models.CharField(max_length=32)),
                ("unit_price_minor_units", models.PositiveBigIntegerField()),
                ("quantity", models.PositiveSmallIntegerField(default=1)),
                ("currency", models.CharField(max_length=3)),
                ("status", models.CharField(choices=[("awaiting_payment", "Awaiting payment"), ("paid", "Paid"), ("cancelled", "Cancelled"), ("fulfilled", "Fulfilled"), ("refunded", "Refunded")], db_index=True, default="awaiting_payment", max_length=24)),
                ("idempotency_key", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="marketplace_orders", to=settings.AUTH_USER_MODEL)),
                ("listing", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="orders", to="api.listing")),
                ("seller", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="received_orders", to="api.sellerprofile")),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.UniqueConstraint(fields=("buyer", "idempotency_key"), name="uniq_order_buyer_idem_key"),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(condition=models.Q(("unit_price_minor_units__gt", 0)), name="order_unit_price_positive"),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(condition=models.Q(("quantity", 1)), name="order_single_listing_quantity"),
        ),
        migrations.AddIndex(
            model_name="order",
            index=models.Index(fields=["buyer", "status", "created_at"], name="order_buyer_status_idx"),
        ),
        migrations.AddIndex(
            model_name="order",
            index=models.Index(fields=["seller", "status", "created_at"], name="order_seller_status_idx"),
        ),
    ]
