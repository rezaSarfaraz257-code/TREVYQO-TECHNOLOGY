from django.db import migrations


def install_refund_execution_update_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    function_name = quote("commerce_guard_refund_execution_update")
    table_name = quote("commerce_refundexecution")
    trigger_name = quote("commerce_refundexecution_guard_update")
    delete_function_name = quote("commerce_reject_refund_execution_delete")
    delete_trigger_name = quote("commerce_refundexecution_guard_delete")

    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {delete_function_name}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $
        BEGIN
            RAISE EXCEPTION 'Refund execution records cannot be deleted'
                USING ERRCODE = '55000';
        END;
        $
        """
    )
    schema_editor.execute(
        f"CREATE TRIGGER {delete_trigger_name} BEFORE DELETE ON {table_name} "
        f"FOR EACH ROW EXECUTE FUNCTION {delete_function_name}()"
    )
    delete_function_name = quote("commerce_reject_refund_execution_delete")
    delete_trigger_name = quote("commerce_refundexecution_guard_delete")

    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {delete_function_name}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $
        BEGIN
            RAISE EXCEPTION 'Refund execution records cannot be deleted'
                USING ERRCODE = '55000';
        END;
        $
        """
    )
    schema_editor.execute(
        f"CREATE TRIGGER {delete_trigger_name} BEFORE DELETE ON {table_name} "
        f"FOR EACH ROW EXECUTE FUNCTION {delete_function_name}()"
    )

    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {function_name}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.refund_request_id IS DISTINCT FROM OLD.refund_request_id
                OR NEW.actor_id IS DISTINCT FROM OLD.actor_id
                OR NEW.original_transaction_id IS DISTINCT FROM OLD.original_transaction_id
                OR NEW.amount_minor_units IS DISTINCT FROM OLD.amount_minor_units
                OR NEW.currency IS DISTINCT FROM OLD.currency
                OR NEW.started_at IS DISTINCT FROM OLD.started_at
            THEN
                RAISE EXCEPTION 'Refund execution financial facts are immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF OLD.provider_refund_transaction_id IS NOT NULL
                AND NEW.provider_refund_transaction_id
                    IS DISTINCT FROM OLD.provider_refund_transaction_id
            THEN
                RAISE EXCEPTION 'Provider refund transaction identity is write-once'
                    USING ERRCODE = '55000';
            END IF;

            IF OLD.status IN ('succeeded', 'rejected')
                AND (
                    NEW.status IS DISTINCT FROM OLD.status
                    OR NEW.provider_message IS DISTINCT FROM OLD.provider_message
                    OR NEW.completed_at IS DISTINCT FROM OLD.completed_at
                    OR NEW.provider_refund_transaction_id
                        IS DISTINCT FROM OLD.provider_refund_transaction_id
                )
            THEN
                RAISE EXCEPTION 'Terminal refund execution records are immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status
                AND NOT (
                    (OLD.status = 'executing'
                        AND NEW.status IN ('succeeded', 'rejected', 'unknown'))
                    OR (OLD.status = 'unknown' AND NEW.status = 'succeeded')
                )
            THEN
                RAISE EXCEPTION 'Invalid refund execution state transition'
                    USING ERRCODE = '55000';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )
    schema_editor.execute(
        f"CREATE TRIGGER {trigger_name} BEFORE UPDATE ON {table_name} "
        f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
    )


def remove_refund_execution_update_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    quote = schema_editor.quote_name
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_refundexecution_guard_delete')} "
        f"ON {quote('commerce_refundexecution')}"
    )
    schema_editor.execute(
        f"DROP FUNCTION IF EXISTS {quote('commerce_reject_refund_execution_delete')}()"
    )
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_refundexecution_guard_delete')} "
        f"ON {quote('commerce_refundexecution')}"
    )
    schema_editor.execute(
        f"DROP FUNCTION IF EXISTS {quote('commerce_reject_refund_execution_delete')}()"
    )
    schema_editor.execute(
        f"DROP TRIGGER IF EXISTS {quote('commerce_refundexecution_guard_update')} "
        f"ON {quote('commerce_refundexecution')}"
    )
    schema_editor.execute(
        f"DROP FUNCTION IF EXISTS {quote('commerce_guard_refund_execution_update')}()"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0013_payment_attempt_snapshot_guard"),
    ]

    operations = [
        migrations.RunPython(
            install_refund_execution_update_guard,
            reverse_code=remove_refund_execution_update_guard,
        ),
    ]
