from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("commerce", "0004_paymentattempt_paymentevent")]

    operations = [
        migrations.AlterField(
            model_name="paymentattempt",
            name="status",
            field=models.CharField(
                choices=[
                    ("initializing", "Initializing"),
                    ("pending", "Pending"),
                    ("succeeded", "Succeeded"),
                    ("failed", "Failed"),
                    ("expired", "Expired"),
                    ("unknown", "Unknown outcome"),
                    ("review_required", "Review required"),
                ],
                db_index=True,
                default="initializing",
                max_length=24,
            ),
        ),
    ]
