import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("commerce", "0003_digitalasset_scan_started_at")]

    operations = [
        migrations.CreateModel(
            name="PaymentAttempt",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider", models.CharField(choices=[("hesabpay", "HesabPay")], default="hesabpay", max_length=24)),
                ("status", models.CharField(choices=[("initializing", "Initializing"), ("pending", "Pending"), ("succeeded", "Succeeded"), ("failed", "Failed"), ("unknown", "Unknown outcome"), ("review_required", "Review required")], db_index=True, default="initializing", max_length=24)),
                ("idempotency_key", models.CharField(max_length=64)),
                ("amount_minor_units", models.PositiveBigIntegerField()),
                ("currency", models.CharField(max_length=3)),
                ("provider_session_id", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("checkout_url", models.URLField(blank=True, max_length=2048)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("provider_transaction_id", models.CharField(blank=True, max_length=128, null=True, unique=True)),
                ("failure_code", models.CharField(blank=True, max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payment_attempts", to="commerce.order")),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="paymentattempt",
            constraint=models.UniqueConstraint(fields=("order", "idempotency_key"), name="uniq_payment_order_idem_key"),
        ),
        migrations.AddConstraint(
            model_name="paymentattempt",
            constraint=models.CheckConstraint(condition=models.Q(("amount_minor_units__gt", 0)), name="payment_attempt_amount_positive"),
        ),
        migrations.AddIndex(
            model_name="paymentattempt",
            index=models.Index(fields=["order", "status", "created_at"], name="payment_order_status_idx"),
        ),
        migrations.CreateModel(
            name="PaymentEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider", models.CharField(default="hesabpay", max_length=24)),
                ("event_type", models.CharField(max_length=32)),
                ("merchant_reference", models.CharField(max_length=64)),
                ("transaction_id", models.CharField(blank=True, max_length=128, null=True)),
                ("session_id", models.CharField(blank=True, max_length=64, null=True)),
                ("amount_minor_units", models.PositiveBigIntegerField(blank=True, null=True)),
                ("failure_stage", models.CharField(blank=True, max_length=64)),
                ("payload_sha256", models.CharField(max_length=64)),
                ("signature_verified", models.BooleanField(default=False)),
                ("processing_result", models.CharField(choices=[("accepted", "Accepted"), ("review_required", "Review required"), ("ignored", "Ignored")], default="accepted", max_length=24)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("attempt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="webhook_events", to="commerce.paymentattempt")),
            ],
            options={"ordering": ["-received_at"]},
        ),
        migrations.AddConstraint(
            model_name="paymentevent",
            constraint=models.UniqueConstraint(condition=models.Q(("transaction_id__isnull", False)), fields=("provider", "transaction_id"), name="uniq_payment_event_transaction"),
        ),
        migrations.AddConstraint(
            model_name="paymentevent",
            constraint=models.UniqueConstraint(condition=models.Q(("session_id__isnull", False), ("transaction_id__isnull", True)), fields=("provider", "session_id", "event_type"), name="uniq_payment_event_session_type"),
        ),
        migrations.AddIndex(
            model_name="paymentevent",
            index=models.Index(fields=["provider", "event_type", "received_at"], name="payment_event_provider_idx"),
        ),
    ]
