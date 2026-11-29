from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


def install_append_only_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    quote = schema_editor.quote_name
    function_name = quote("commerce_reject_financial_mutation")
    dollar = "$" * 2
    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {quote("commerce_reject_refund_execution_delete")}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS {dollar}
        BEGIN
            RAISE EXCEPTION 'Refund execution records cannot be deleted'
                USING ERRCODE = '55000';
        END;
        {dollar}
        """
    )
    schema_editor.execute(
        f"CREATE TRIGGER {quote('commerce_refundexecution_no_delete')} "
        f"BEFORE DELETE ON {quote('commerce_refundexecution')} "
        f"FOR EACH ROW EXECUTE FUNCTION {quote('commerce_reject_refund_execution_delete')}()"
    )
    schema_editor.execute(
        f"CREATE TRIGGER {quote('commerce_refundexecution_no_truncate')} "
        f"BEFORE TRUNCATE ON {quote('commerce_refundexecution')} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {function_name}()"
    )
    for table in (
        "commerce_refundexecutionevent",
        "commerce_ledgerreversaljournal",
        "commerce_ledgerreversalentry",
    ):
        quoted = quote(table)
        schema_editor.execute(
            f"CREATE TRIGGER {quote(table + '_no_update_delete')} "
            f"BEFORE UPDATE OR DELETE ON {quoted} "
            f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
        )
        schema_editor.execute(
            f"CREATE TRIGGER {quote(table + '_no_truncate')} "
            f"BEFORE TRUNCATE ON {quoted} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {function_name}()"
        )


def remove_append_only_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    quote = schema_editor.quote_name
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_refundexecution_no_delete')} "
        f"ON {quote('commerce_refundexecution')}"
    )
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_refundexecution_no_truncate')} "
        f"ON {quote('commerce_refundexecution')}"
    )
    schema_editor.execute(
        f"DROP FUNCTION IF EXISTS {quote('commerce_reject_refund_execution_delete')}()"
    )
    for table in (
        "commerce_refundexecutionevent",
        "commerce_ledgerreversaljournal",
        "commerce_ledgerreversalentry",
    ):
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS {quote(table + '_no_update_delete')} ON {quote(table)}"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS {quote(table + '_no_truncate')} ON {quote(table)}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0010_financial_event_choice_constraints"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RefundExecution",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("status", models.CharField(max_length=16, choices=[("executing", "Executing"), ("succeeded", "Succeeded"), ("rejected", "Rejected"), ("unknown", "Outcome unknown; reconciliation required")], default="executing", db_index=True)),
                ("original_transaction_id", models.CharField(max_length=128)),
                ("provider_refund_transaction_id", models.CharField(max_length=128, null=True, blank=True, unique=True)),
                ("amount_minor_units", models.PositiveBigIntegerField()),
                ("currency", models.CharField(max_length=3)),
                ("provider_message", models.CharField(max_length=240, blank=True)),
                ("started_at", models.DateTimeField(auto_now_add=True)),
                ("completed_at", models.DateTimeField(null=True, blank=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="executed_refunds", to=settings.AUTH_USER_MODEL)),
                ("refund_request", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="execution", to="commerce.refundrequest")),
            ],
            options={"ordering": ["-started_at", "-id"]},
        ),
        migrations.CreateModel(
            name="RefundExecutionEvent",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("status", models.CharField(max_length=16, choices=[("executing", "Executing"), ("succeeded", "Succeeded"), ("rejected", "Rejected"), ("unknown", "Outcome unknown; reconciliation required")])),
                ("message", models.CharField(max_length=240, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="refund_execution_events", to=settings.AUTH_USER_MODEL)),
                ("execution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="commerce.refundexecution")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.CreateModel(
            name="LedgerReversalJournal",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("provider_refund_transaction_id", models.CharField(max_length=128, unique=True)),
                ("gross_minor_units", models.PositiveBigIntegerField()),
                ("platform_fee_minor_units", models.PositiveBigIntegerField(default=0)),
                ("seller_net_minor_units", models.PositiveBigIntegerField()),
                ("currency", models.CharField(max_length=3)),
                ("description", models.CharField(max_length=180)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("execution", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="reversal_journal", to="commerce.refundexecution")),
                ("original_journal", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="reversals", to="commerce.ledgerjournal")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.CreateModel(
            name="LedgerReversalEntry",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("side", models.CharField(max_length=8, choices=[("debit", "Debit"), ("credit", "Credit")])),
                ("amount_minor_units", models.PositiveBigIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="reversal_entries", to="commerce.ledgeraccount")),
                ("journal", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entries", to="commerce.ledgerreversaljournal")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="refundexecution",
            constraint=models.CheckConstraint(condition=models.Q(status__in=["executing", "succeeded", "rejected", "unknown"]), name="refund_execution_status_valid"),
        ),
        migrations.AddConstraint(
            model_name="refundexecutionevent",
            constraint=models.CheckConstraint(condition=models.Q(status__in=["executing", "succeeded", "rejected", "unknown"]), name="refund_execution_event_status_valid"),
        ),
        migrations.AddConstraint(
            model_name="ledgerreversaljournal",
            constraint=models.CheckConstraint(condition=models.Q(gross_minor_units__gt=0), name="ledger_reversal_gross_positive"),
        ),
        migrations.AddConstraint(
            model_name="ledgerreversaljournal",
            constraint=models.CheckConstraint(condition=models.Q(gross_minor_units=models.F("platform_fee_minor_units") + models.F("seller_net_minor_units")), name="ledger_reversal_amounts_balance"),
        ),
        migrations.AddConstraint(
            model_name="ledgerreversalentry",
            constraint=models.CheckConstraint(condition=models.Q(amount_minor_units__gt=0), name="ledger_reversal_entry_positive"),
        ),
        migrations.AddConstraint(
            model_name="ledgerreversalentry",
            constraint=models.UniqueConstraint(fields=("journal", "account", "side"), name="uniq_ledger_reversal_account_side"),
        ),
        migrations.RunPython(install_append_only_guards, reverse_code=remove_append_only_guards),
    ]
