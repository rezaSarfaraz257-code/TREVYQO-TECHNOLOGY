from rest_framework import serializers

from .models import AuditEvent


class OrganizationAuditEventSerializer(serializers.ModelSerializer):
    actor_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = AuditEvent
        fields = [
            "id", "actor_id", "action", "target_type", "target_id",
            "metadata", "created_at",
        ]
        read_only_fields = fields
