from django.db import migrations


TRIGGER_NAME = "commerce_order_snapshot_immutable"
FUNCTION_NAME = "commerce_reject_order_snapshot_mutation"
TABLE_NAME = "commerce_order"
IMMUTABLE_COLUMNS = (
    "buyer_id",
    "seller_id",
    "listing_id",
    "item_title",
    "item_kind",
    "unit_price_minor_units",
    "quantity",
    "currency",
    "idempotency_key",
    "created_at",
)


def install_order_snapshot_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    quote = schema_editor.quote_name
    table = quote(TABLE_NAME)
    trigger = quote(TRIGGER_NAME)

    if vendor == "postgresql":
        function = quote(FUNCTION_NAME)
        schema_editor.execute(
            f"""
            CREATE OR REPLACE FUNCTION {function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF ROW(
                    NEW.buyer_id, NEW.seller_id, NEW.listing_id, NEW.item_title,
                    NEW.item_kind, NEW.unit_price_minor_units, NEW.quantity,
                    NEW.currency, NEW.idempotency_key, NEW.created_at
                ) IS DISTINCT FROM ROW(
                    OLD.buyer_id, OLD.seller_id, OLD.listing_id, OLD.item_title,
                    OLD.item_kind, OLD.unit_price_minor_units, OLD.quantity,
                    OLD.currency, OLD.idempotency_key, OLD.created_at
                ) THEN
                    RAISE EXCEPTION 'Order purchase snapshot fields are immutable'
                        USING ERRCODE = '55000';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
        columns = ", ".join(quote(column) for column in IMMUTABLE_COLUMNS)
        schema_editor.execute(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE OF {columns} ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )
    elif vendor == "sqlite":
        changed = " OR ".join(
            f"NEW.{quote(column)} IS NOT OLD.{quote(column)}"
            for column in IMMUTABLE_COLUMNS
        )
        columns = ", ".join(quote(column) for column in IMMUTABLE_COLUMNS)
        schema_editor.execute(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE OF {columns} ON {table} "
            f"FOR EACH ROW WHEN {changed} "
            "BEGIN SELECT RAISE(ABORT, 'Order purchase snapshot fields are immutable'); END"
        )


def remove_order_snapshot_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    quote = schema_editor.quote_name
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote(TRIGGER_NAME)} ON {quote(TABLE_NAME)}"
        if vendor == "postgresql"
        else f"DROP TRIGGER IF EXISTS {quote(TRIGGER_NAME)}"
    )
    if vendor == "postgresql":
        schema_editor.execute(
            f"DROP FUNCTION IF EXISTS {quote(FUNCTION_NAME)}()"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0010_financial_event_choice_constraints"),
    ]

    operations = [
        migrations.RunPython(
            install_order_snapshot_guard,
            reverse_code=remove_order_snapshot_guard,
        ),
    ]
