from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied

from .models import AuditEvent, Membership, Organization, Workspace


class OrganizationSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = ["id", "name", "slug", "role", "created_at"]
        read_only_fields = ["id", "role", "created_at"]

    def get_role(self, organization):
        # List querysets annotate this value to avoid one membership query per row.
        annotated_role = getattr(organization, "membership_role", None)
        if annotated_role is not None:
            return annotated_role
        # Creation responses are not annotated, so resolve the new owner's role.
        return Membership.objects.filter(
            organization=organization, user=self.context["request"].user
        ).values_list("role", flat=True).first()

    @transaction.atomic
    def create(self, validated_data):
        organization = Organization.objects.create(created_by=self.context["request"].user, **validated_data)
        Membership.objects.create(
            organization=organization,
            user=self.context["request"].user,
            role=Membership.Role.OWNER,
        )
        AuditEvent.objects.create(
            organization=organization,
            actor=self.context["request"].user,
            action="organization.created",
            target_type="organization",
            target_id=str(organization.pk),
        )
        return organization


class WorkspaceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Workspace
        fields = ["id", "organization", "name", "slug", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_organization(self, organization):
        if self.instance is not None and organization.pk != self.instance.organization_id:
            raise serializers.ValidationError("A workspace cannot be moved between organizations.")
        user = self.context["request"].user
        if not Membership.objects.filter(organization=organization, user=user).exists():
            raise serializers.ValidationError("Organization not found.")
        return organization

    @transaction.atomic
    def create(self, validated_data):
        # Lock the membership row so a concurrent role downgrade/removal cannot
        # race the authorization check and workspace insertion.
        membership = Membership.objects.select_for_update().filter(
            organization=validated_data["organization"],
            user=self.context["request"].user,
        ).first()
        if membership is None:
            raise NotFound("Organization not found.")
        if membership.role not in {Membership.Role.OWNER, Membership.Role.ADMIN}:
            raise PermissionDenied("Administrator privileges are required.")
        workspace = super().create(validated_data)
        AuditEvent.objects.create(
            organization=workspace.organization,
            actor=self.context["request"].user,
            action="workspace.created",
            target_type="workspace",
            target_id=str(workspace.pk),
        )
        return workspace


class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ["id", "user", "role", "created_at"]
        read_only_fields = ["id", "user", "created_at"]

    def validate(self, attrs):
        unknown_fields = set(self.initial_data) - {"role"}
        if unknown_fields:
            raise serializers.ValidationError({
                field: "This field is not editable through membership management."
                for field in sorted(unknown_fields)
            })
        if not attrs:
            raise serializers.ValidationError("Provide a role change.")
        return attrs

    def validate_role(self, value):
        if value not in {Membership.Role.ADMIN, Membership.Role.MEMBER}:
            raise serializers.ValidationError("Only administrator or member roles can be assigned here.")
        return value
