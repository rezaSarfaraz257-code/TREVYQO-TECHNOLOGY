import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0006_financial_ledger"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RefundRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("amount_minor_units", models.PositiveBigIntegerField()),
                ("currency", models.CharField(max_length=3)),
                ("idempotency_key", models.CharField(max_length=64)),
                ("reason", models.CharField(max_length=500)),
                ("status", models.CharField(choices=[("requested", "Requested"), ("approved", "Approved for manual provider processing"), ("rejected", "Rejected")], db_index=True, default="requested", max_length=16)),
                ("review_note", models.CharField(blank=True, max_length=500)),
                ("requested_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("order", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="refund_request", to="commerce.order")),
                ("payment_attempt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="refund_requests", to="commerce.paymentattempt")),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="refund_requests", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reviewed_refund_requests", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-requested_at", "-id"]},
        ),
        migrations.CreateModel(
            name="RefundReviewEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("decision", models.CharField(choices=[("approved", "Approved"), ("rejected", "Rejected")], max_length=16)),
                ("note", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="refund_review_events", to=settings.AUTH_USER_MODEL)),
                ("refund_request", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="review_events", to="commerce.refundrequest")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="refundrequest",
            constraint=models.UniqueConstraint(fields=("requested_by", "idempotency_key"), name="uniq_refund_requester_idem_key"),
        ),
        migrations.AddConstraint(
            model_name="refundrequest",
            constraint=models.CheckConstraint(condition=models.Q(("amount_minor_units__gt", 0)), name="refund_request_amount_positive"),
        ),
        migrations.AddIndex(
            model_name="refundrequest",
            index=models.Index(fields=["status", "requested_at"], name="refund_status_date_idx"),
        ),
    ]
