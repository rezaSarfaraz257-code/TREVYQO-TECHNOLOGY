from rest_framework import serializers

from .models import PaymentAttempt


class PaymentAttemptSerializer(serializers.ModelSerializer):
    order_id = serializers.UUIDField(source="order.id", read_only=True)

    class Meta:
        model = PaymentAttempt
        fields = [
            "id", "order_id", "provider", "status", "amount_minor_units",
            "currency", "checkout_url", "expires_at", "failure_code",
            "created_at", "updated_at",
        ]
        read_only_fields = fields
