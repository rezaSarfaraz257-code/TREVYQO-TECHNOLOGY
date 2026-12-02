from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0002_subscription_lifecycle_events")]

    operations = [
        migrations.AddField(
            model_name="subscriptionevent",
            name="request_fingerprint",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
