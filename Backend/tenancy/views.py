from rest_framework import generics, permissions

from .models import Organization, Workspace
from .serializers import OrganizationSerializer, WorkspaceSerializer


class OrganizationListCreateView(generics.ListCreateAPIView):
    serializer_class = OrganizationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Organization.objects.filter(
            memberships__user=self.request.user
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
