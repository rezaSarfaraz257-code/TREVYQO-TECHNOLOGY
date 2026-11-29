from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0009_financial_truncate_guards"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="paymentevent",
            constraint=models.CheckConstraint(
                condition=models.Q(event_type__in=["payment_success", "payment_failure"]),
                name="payment_event_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="paymentevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    processing_result__in=["accepted", "review_required", "ignored"]
                ),
                name="payment_event_result_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="refundreviewevent",
            constraint=models.CheckConstraint(
                condition=models.Q(decision__in=["approved", "rejected"]),
                name="refund_review_decision_valid",
            ),
        ),
    ]
