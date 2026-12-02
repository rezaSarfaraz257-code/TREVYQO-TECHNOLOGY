from rest_framework import generics, permissions
from rest_framework.exceptions import NotFound, PermissionDenied

from .models import AuditEvent, Membership
from .audit_serializers import OrganizationAuditEventSerializer


class OrganizationAuditEventListView(generics.ListAPIView):
    """Tenant-scoped immutable audit history, visible only to Owner/Admin."""

    serializer_class = OrganizationAuditEventSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        organization_id = self.kwargs["organization_id"]
        membership = Membership.objects.filter(
            organization_id=organization_id, user=self.request.user
        ).first()
        if membership is None:
            raise NotFound("Organization not found.")
        if membership.role not in {Membership.Role.OWNER, Membership.Role.ADMIN}:
            raise PermissionDenied("Administrator privileges are required to view audit history.")
        return AuditEvent.objects.filter(
            organization_id=organization_id
        ).order_by("-created_at", "-id")
