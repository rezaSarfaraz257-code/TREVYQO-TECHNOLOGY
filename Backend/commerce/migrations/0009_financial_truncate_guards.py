from django.db import migrations


APPEND_ONLY_TABLES = (
    "commerce_paymentevent",
    "commerce_ledgeraccount",
    "commerce_ledgerjournal",
    "commerce_ledgerentry",
    "commerce_refundreviewevent",
)


def install_financial_truncate_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    function_name = quote("commerce_reject_financial_mutation")
    for table in APPEND_ONLY_TABLES:
        quoted_table = quote(table)
        trigger_name = quote(f"{table}_no_truncate")
        schema_editor.execute(
            f"CREATE TRIGGER {trigger_name} "
            f"BEFORE TRUNCATE ON {quoted_table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {function_name}()"
        )


def remove_financial_truncate_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    for table in APPEND_ONLY_TABLES:
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS {quote(f'{table}_no_truncate')} "
            f"ON {quote(table)}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0008_financial_append_only_guards"),
    ]

    operations = [
        migrations.RunPython(
            install_financial_truncate_guards,
            reverse_code=remove_financial_truncate_guards,
        ),
    ]
