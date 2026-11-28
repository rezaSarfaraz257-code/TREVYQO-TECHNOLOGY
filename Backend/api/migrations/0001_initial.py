import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80, unique=True)),
                ("slug", models.SlugField(max_length=100, unique=True)),
                ("description", models.CharField(blank=True, max_length=300)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["name"], "verbose_name_plural": "categories"},
        ),
        migrations.CreateModel(
            name="SellerProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("display_name", models.CharField(max_length=80)),
                ("bio", models.CharField(blank=True, max_length=500)),
                ("website_url", models.URLField(blank=True, max_length=200)),
                ("is_approved", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="seller_profile", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["display_name", "id"]},
        ),
        migrations.CreateModel(
            name="Listing",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=120)),
                ("slug", models.SlugField(blank=True, max_length=150, unique=True)),
                ("summary", models.CharField(max_length=240)),
                ("description", models.TextField(max_length=10000)),
                ("kind", models.CharField(choices=[("digital_product", "Digital product"), ("professional_service", "Professional service")], max_length=32)),
                ("price_minor_units", models.PositiveBigIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ("currency", models.CharField(max_length=3, validators=[django.core.validators.RegexValidator(message="Currency must be a three-letter uppercase ISO-style code.", regex="^[A-Z]{3}$")])),
                ("status", models.CharField(choices=[("draft", "Draft"), ("pending_review", "Pending review"), ("published", "Published"), ("rejected", "Rejected"), ("archived", "Archived")], db_index=True, default="draft", max_length=20)),
                ("moderation_note", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="listings", to="api.category")),
                ("seller", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="listings", to="api.sellerprofile")),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddIndex(model_name="listing", index=models.Index(fields=["status", "created_at"], name="listing_status_created_idx")),
        migrations.AddIndex(model_name="listing", index=models.Index(fields=["category", "status"], name="listing_category_status_idx")),
        migrations.AddConstraint(model_name="listing", constraint=models.CheckConstraint(condition=models.Q(("price_minor_units__gt", 0)), name="listing_price_positive")),
    ]
