from django.db import transaction
from django.db.models import OuterRef, Subquery
from rest_framework import generics, permissions, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from .models import AuditEvent, Membership, Organization, Workspace
from .serializers import MembershipSerializer, OrganizationSerializer, WorkspaceSerializer


class OrganizationListCreateView(generics.ListCreateAPIView):
    serializer_class = OrganizationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        role_for_user = Membership.objects.filter(
            organization_id=OuterRef("pk"),
            user=self.request.user,
        ).values("role")[:1]
        return Organization.objects.filter(
            memberships__user=self.request.user
        ).annotate(
            membership_role=Subquery(role_for_user)
        ).distinct().order_by("name", "id")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["request"] = self.request
        return context


class WorkspaceListCreateView(generics.ListCreateAPIView):
    serializer_class = WorkspaceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = Workspace.objects.filter(
            organization__memberships__user=self.request.user
        ).select_related("organization").distinct()
        organization_id = self.request.query_params.get("organization")
        if organization_id:
            if not organization_id.isdecimal():
                return queryset.none()
            queryset = queryset.filter(organization_id=int(organization_id))
        return queryset

    def perform_create(self, serializer):
        serializer.save()


class OrganizationMembershipListView(generics.ListAPIView):
    serializer_class = MembershipSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        organization_id = self.kwargs["organization_id"]
        if not Membership.objects.filter(
            organization_id=organization_id, user=self.request.user
        ).exists():
            raise NotFound("Organization not found.")
        return Membership.objects.filter(
            organization_id=organization_id
        ).select_related("user").order_by("created_at", "id")


class OrganizationMembershipDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = MembershipSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        organization_id = self.kwargs["organization_id"]
        if not Membership.objects.filter(
            organization_id=organization_id, user=self.request.user
        ).exists():
            return Membership.objects.none()
        return Membership.objects.filter(
            organization_id=organization_id
        ).select_related("user")

    def _locked_owner_and_target(self):
        organization_id = self.kwargs["organization_id"]
        # Serialize all membership mutations for one tenant through its
        # organization row, then re-check the actor's authority under lock.
        try:
            Organization.objects.select_for_update().get(pk=organization_id)
        except Organization.DoesNotExist:
            raise NotFound("Organization not found.")
        actor_membership = Membership.objects.select_for_update().filter(
            organization_id=organization_id, user=self.request.user
        ).first()
        if actor_membership is None:
            raise NotFound("Organization not found.")
        if actor_membership.role != Membership.Role.OWNER:
            raise PermissionDenied("Only organization owners can manage memberships.")
        target = Membership.objects.select_for_update().filter(
            organization_id=organization_id, pk=self.kwargs["pk"]
        ).first()
        if target is None:
            raise NotFound("Membership not found.")
        return target

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        target = self._locked_owner_and_target()
        serializer = self.get_serializer(target, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        new_role = serializer.validated_data.get("role", target.role)
        if target.role == Membership.Role.OWNER and new_role != Membership.Role.OWNER:
            other_owners = Membership.objects.filter(
                organization_id=target.organization_id,
                role=Membership.Role.OWNER,
            ).exclude(pk=target.pk).count()
            if other_owners < 1:
                raise PermissionDenied("An organization must retain at least one owner.")
        old_role = target.role
        if new_role == old_role:
            return Response(self.get_serializer(target).data)
        target.role = new_role
        target.save(update_fields=["role"])
        AuditEvent.objects.create(
            organization_id=target.organization_id,
            actor=request.user,
            action="membership.role_changed",
            target_type="membership",
            target_id=str(target.pk),
            metadata={"from": old_role, "to": new_role},
        )
        return Response(self.get_serializer(target).data)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        target = self._locked_owner_and_target()
        if target.role == Membership.Role.OWNER:
            other_owners = Membership.objects.filter(
                organization_id=target.organization_id,
                role=Membership.Role.OWNER,
            ).exclude(pk=target.pk).count()
            if other_owners < 1:
                raise PermissionDenied("An organization must retain at least one owner.")
        target_id = target.pk
        organization_id = target.organization_id
        target.delete()
        AuditEvent.objects.create(
            organization_id=organization_id,
            actor=request.user,
            action="membership.removed",
            target_type="membership",
            target_id=str(target_id),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
