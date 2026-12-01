import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tenancy", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="subscription",
            name="status",
            field=models.CharField(
                choices=[
                    ("trialing", "Trialing"),
                    ("active", "Active"),
                    ("past_due", "Past due"),
                    ("canceled", "Canceled"),
                    ("suspended", "Suspended"),
                    ("expired", "Expired"),
                    ("incomplete", "Incomplete"),
                ],
                default="incomplete",
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="subscription",
            name="subscription_status_valid",
        ),
        migrations.AddConstraint(
            model_name="subscription",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=[
                    "trialing", "active", "past_due", "canceled",
                    "suspended", "expired", "incomplete",
                ]),
                name="subscription_status_valid",
            ),
        ),
        migrations.CreateModel(
            name="SubscriptionEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(max_length=64)),
                ("source", models.CharField(
                    choices=[("system", "System"), ("provider", "Verified provider"), ("admin", "Administrator")],
                    default="system",
                    max_length=12,
                )),
                ("from_status", models.CharField(blank=True, max_length=16)),
                ("to_status", models.CharField(blank=True, max_length=16)),
                ("idempotency_key", models.CharField(blank=True, max_length=160, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="subscription_events", to=settings.AUTH_USER_MODEL,
                )),
                ("from_plan", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="subscription_events_from", to="tenancy.plan",
                )),
                ("organization", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="subscription_events", to="tenancy.organization",
                )),
                ("subscription", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="events", to="tenancy.subscription",
                )),
                ("to_plan", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="subscription_events_to", to="tenancy.plan",
                )),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddIndex(
            model_name="subscriptionevent",
            index=models.Index(fields=["organization", "-created_at"], name="sub_event_org_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="subscriptionevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(idempotency_key__isnull=False),
                fields=("organization", "idempotency_key"),
                name="uniq_org_subscription_event_key",
            ),
        ),
    ]
