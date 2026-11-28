import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0002_seed_categories"),
        ("commerce", "0005_paymentattempt_expired_status"),
    ]

    operations = [
        migrations.CreateModel(
            name="LedgerAccount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("account_type", models.CharField(choices=[("provider_clearing", "Provider clearing"), ("seller_payable", "Seller payable"), ("platform_revenue", "Platform revenue")], max_length=32)),
                ("currency", models.CharField(max_length=3)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("seller", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="ledger_accounts", to="api.sellerprofile")),
            ],
        ),
        migrations.CreateModel(
            name="LedgerJournal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source", models.CharField(choices=[("hesabpay_payment", "HesabPay payment")], max_length=32)),
                ("provider_transaction_id", models.CharField(max_length=128, unique=True)),
                ("gross_minor_units", models.PositiveBigIntegerField()),
                ("platform_fee_minor_units", models.PositiveBigIntegerField(default=0)),
                ("seller_net_minor_units", models.PositiveBigIntegerField()),
                ("currency", models.CharField(max_length=3)),
                ("description", models.CharField(max_length=180)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("order", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_journal", to="commerce.order")),
                ("payment_attempt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_journals", to="commerce.paymentattempt")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.CreateModel(
            name="LedgerEntry",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("side", models.CharField(choices=[("debit", "Debit"), ("credit", "Credit")], max_length=8)),
                ("amount_minor_units", models.PositiveBigIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entries", to="commerce.ledgeraccount")),
                ("journal", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entries", to="commerce.ledgerjournal")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="ledgeraccount",
            constraint=models.UniqueConstraint(condition=models.Q(("seller__isnull", False)), fields=("account_type", "seller", "currency"), name="uniq_ledger_seller_account"),
        ),
        migrations.AddConstraint(
            model_name="ledgeraccount",
            constraint=models.UniqueConstraint(condition=models.Q(("seller__isnull", True)), fields=("account_type", "currency"), name="uniq_ledger_platform_account"),
        ),
        migrations.AddConstraint(
            model_name="ledgeraccount",
            constraint=models.CheckConstraint(condition=(models.Q(("account_type", "seller_payable"), ("seller__isnull", False)) | models.Q(("account_type__in", ["provider_clearing", "platform_revenue"]), ("seller__isnull", True))), name="ledger_account_owner_matches_type"),
        ),
        migrations.AddConstraint(
            model_name="ledgerjournal",
            constraint=models.CheckConstraint(condition=models.Q(("gross_minor_units__gt", 0)), name="ledger_journal_gross_positive"),
        ),
        migrations.AddConstraint(
            model_name="ledgerjournal",
            constraint=models.CheckConstraint(condition=models.Q(("seller_net_minor_units__gt", 0)), name="ledger_journal_seller_net_positive"),
        ),
        migrations.AddConstraint(
            model_name="ledgerjournal",
            constraint=models.CheckConstraint(condition=models.Q(("gross_minor_units", models.F("platform_fee_minor_units") + models.F("seller_net_minor_units"))), name="ledger_journal_amounts_balance"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("journal", "account", "side"), name="uniq_ledger_journal_account_side"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.CheckConstraint(condition=models.Q(("amount_minor_units__gt", 0)), name="ledger_entry_amount_positive"),
        ),
        migrations.AddIndex(
            model_name="ledgeraccount",
            index=models.Index(fields=["seller", "currency"], name="ledger_seller_ccy_idx"),
        ),
        migrations.AddIndex(
            model_name="ledgerjournal",
            index=models.Index(fields=["currency", "created_at"], name="ledger_journal_ccy_date_idx"),
        ),
        migrations.AddIndex(
            model_name="ledgerentry",
            index=models.Index(fields=["account", "created_at"], name="ledger_entry_account_date_idx"),
        ),
    ]
