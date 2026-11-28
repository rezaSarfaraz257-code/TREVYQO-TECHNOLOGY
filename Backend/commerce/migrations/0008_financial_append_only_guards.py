from django.db import migrations


APPEND_ONLY_TABLES = (
    "commerce_paymentevent",
    "commerce_ledgeraccount",
    "commerce_ledgerjournal",
    "commerce_ledgerentry",
    "commerce_refundreviewevent",
)


def install_financial_append_only_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    function_name = quote("commerce_reject_financial_mutation")
    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {function_name}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Financial audit and posted ledger records are append-only'
                USING ERRCODE = '55000';
        END;
        $$
        """
    )

    for table in APPEND_ONLY_TABLES:
        quoted_table = quote(table)
        row_trigger = quote(f"{table}_no_update_delete")
        truncate_trigger = quote(f"{table}_no_truncate")
        schema_editor.execute(
            f"CREATE TRIGGER {row_trigger} "
            f"BEFORE UPDATE OR DELETE ON {quoted_table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
        )
        schema_editor.execute(
            f"CREATE TRIGGER {truncate_trigger} "
            f"BEFORE TRUNCATE ON {quoted_table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {function_name}()"
        )


def remove_financial_append_only_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    function_name = quote("commerce_reject_financial_mutation")
    for table in APPEND_ONLY_TABLES:
        quoted_table = quote(table)
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS {quote(f'{table}_no_update_delete')} "
            f"ON {quoted_table}"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS {quote(f'{table}_no_truncate')} "
            f"ON {quoted_table}"
        )
    schema_editor.execute(f"DROP FUNCTION IF EXISTS {function_name}()")


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0007_refund_workflow"),
    ]

    operations = [
        migrations.RunPython(
            install_financial_append_only_guards,
            reverse_code=remove_financial_append_only_guards,
        ),
    ]
