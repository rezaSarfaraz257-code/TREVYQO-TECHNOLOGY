from django.urls import path

from .views import (
    OrganizationListCreateView,
    OrganizationMembershipDetailView,
    OrganizationMembershipListView,
    WorkspaceListCreateView,
)
from .workspace_views import WorkspaceDetailView

urlpatterns = [
    path("organizations/", OrganizationListCreateView.as_view(), name="organization-list-create"),
    path("workspaces/", WorkspaceListCreateView.as_view(), name="workspace-list-create"),
    path("workspaces/<int:pk>/", WorkspaceDetailView.as_view(), name="workspace-detail"),
    path("organizations/<int:organization_id>/memberships/", OrganizationMembershipListView.as_view(), name="organization-membership-list"),
    path("organizations/<int:organization_id>/memberships/<int:pk>/", OrganizationMembershipDetailView.as_view(), name="organization-membership-detail"),
]
