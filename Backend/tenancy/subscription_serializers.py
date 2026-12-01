from rest_framework import serializers

from .models import Plan, Subscription, SubscriptionEvent


class PlanCatalogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ["code", "name", "monthly_price_minor_units", "currency", "entitlements"]
        read_only_fields = fields


class OrganizationSubscriptionSerializer(serializers.ModelSerializer):
    plan_code = serializers.CharField(source="plan.code", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id", "plan_code", "plan_name", "status", "current_period_end", "created_at",
        ]
        read_only_fields = fields


class SubscriptionEventSerializer(serializers.ModelSerializer):
    from_plan_code = serializers.CharField(source="from_plan.code", read_only=True, allow_null=True)
    to_plan_code = serializers.CharField(source="to_plan.code", read_only=True, allow_null=True)

    class Meta:
        model = SubscriptionEvent
        fields = [
            "id", "event_type", "source", "from_status", "to_status",
            "from_plan_code", "to_plan_code", "created_at",
        ]
        read_only_fields = fields
