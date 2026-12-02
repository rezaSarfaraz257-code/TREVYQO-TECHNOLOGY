from django.db import transaction
from rest_framework import generics, permissions, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from .models import AuditEvent, Membership, Organization, Workspace
from .serializers import WorkspaceSerializer


class WorkspaceDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Tenant-scoped workspace detail; mutations require Owner/Admin authority."""

    serializer_class = WorkspaceSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return Workspace.objects.filter(
            organization__memberships__user=self.request.user
        ).select_related("organization").distinct()

    def _locked_workspace_and_actor(self):
        workspace_id = self.kwargs["pk"]
        organization_id = Workspace.objects.filter(pk=workspace_id).values_list(
            "organization_id", flat=True
        ).first()
        if organization_id is None:
            raise NotFound("Workspace not found.")

        # Use the organization row as the common lock for membership changes
        # and workspace mutations, then re-check authority while holding it.
        try:
            Organization.objects.select_for_update().get(pk=organization_id)
        except Organization.DoesNotExist:
            raise NotFound("Workspace not found.")
        actor = Membership.objects.select_for_update().filter(
            organization_id=organization_id, user=self.request.user
        ).first()
        if actor is None:
            raise NotFound("Workspace not found.")
        if actor.role not in {Membership.Role.OWNER, Membership.Role.ADMIN}:
            raise PermissionDenied("Administrator privileges are required.")
        workspace = Workspace.objects.select_for_update().filter(
            pk=workspace_id, organization_id=organization_id
        ).first()
        if workspace is None:
            raise NotFound("Workspace not found.")
        return workspace

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        workspace = self._locked_workspace_and_actor()
        serializer = self.get_serializer(workspace, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        AuditEvent.objects.create(
            organization=updated.organization,
            actor=request.user,
            action="workspace.updated",
            target_type="workspace",
            target_id=str(updated.pk),
        )
        return Response(self.get_serializer(updated).data)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        workspace = self._locked_workspace_and_actor()
        workspace_id = workspace.pk
        organization_id = workspace.organization_id
        workspace.delete()
        AuditEvent.objects.create(
            organization_id=organization_id,
            actor=request.user,
            action="workspace.deleted",
            target_type="workspace",
            target_id=str(workspace_id),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
