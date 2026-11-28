from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("commerce", "0002_digitalasset_assetdownload")]

    operations = [
        migrations.AlterField(
            model_name="digitalasset",
            name="scan_status",
            field=models.CharField(
                choices=[
                    ("pending_scan", "Pending scan"),
                    ("scanning", "Scanning"),
                    ("ready", "Ready"),
                    ("rejected", "Rejected"),
                ],
                db_index=True,
                default="pending_scan",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="digitalasset",
            name="scan_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
