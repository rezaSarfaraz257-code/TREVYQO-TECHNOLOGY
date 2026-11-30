from django.db import migrations


def install_payment_attempt_snapshot_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {quote("commerce_guard_payment_attempt_snapshot")}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.order_id IS DISTINCT FROM NEW.order_id
               OR OLD.provider IS DISTINCT FROM NEW.provider
               OR OLD.idempotency_key IS DISTINCT FROM NEW.idempotency_key
               OR OLD.amount_minor_units IS DISTINCT FROM NEW.amount_minor_units
               OR OLD.currency IS DISTINCT FROM NEW.currency THEN
                RAISE EXCEPTION 'Payment attempt financial snapshot is immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF (OLD.provider_session_id IS NOT NULL
                    AND OLD.provider_session_id IS DISTINCT FROM NEW.provider_session_id)
               OR (OLD.provider_transaction_id IS NOT NULL
                    AND OLD.provider_transaction_id IS DISTINCT FROM NEW.provider_transaction_id)
               OR (OLD.checkout_url <> ''
                    AND OLD.checkout_url IS DISTINCT FROM NEW.checkout_url)
               OR (OLD.expires_at IS NOT NULL
                    AND OLD.expires_at IS DISTINCT FROM NEW.expires_at) THEN
                RAISE EXCEPTION 'Payment provider references are write-once'
                    USING ERRCODE = '55000';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )
    schema_editor.execute(
        f"CREATE TRIGGER {quote('commerce_paymentattempt_snapshot_guard')} "
        f"BEFORE UPDATE ON {quote('commerce_paymentattempt')} "
        f"FOR EACH ROW EXECUTE FUNCTION "
        f"{quote('commerce_guard_payment_attempt_snapshot')}()"
    )


def remove_payment_attempt_snapshot_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_paymentattempt_snapshot_guard')} "
        f"ON {quote('commerce_paymentattempt')}"
    )
    schema_editor.execute(
        f"DROP FUNCTION IF EXISTS {quote('commerce_guard_payment_attempt_snapshot')}()"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0012_refund_execution_and_reversal"),
    ]

    operations = [
        migrations.RunPython(
            install_payment_attempt_snapshot_guard,
            reverse_code=remove_payment_attempt_snapshot_guard,
        ),
    ]
