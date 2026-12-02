from django.urls import path

from .views import (
    OrganizationListCreateView,
    OrganizationMembershipDetailView,
    OrganizationMembershipListView,
    WorkspaceListCreateView,
)
from .workspace_views import WorkspaceDetailView
from .audit_views import OrganizationAuditEventListView
from .subscription_views import (
    OrganizationSubscriptionEventListView,
    OrganizationSubscriptionView,
    PlanCatalogView,
)

urlpatterns = [
    path("organizations/", OrganizationListCreateView.as_view(), name="organization-list-create"),
    path("workspaces/", WorkspaceListCreateView.as_view(), name="workspace-list-create"),
    path("workspaces/<int:pk>/", WorkspaceDetailView.as_view(), name="workspace-detail"),
    path("organizations/<int:organization_id>/memberships/", OrganizationMembershipListView.as_view(), name="organization-membership-list"),
    path("organizations/<int:organization_id>/memberships/<int:pk>/", OrganizationMembershipDetailView.as_view(), name="organization-membership-detail"),
    path("organizations/<int:organization_id>/audit-events/", OrganizationAuditEventListView.as_view(), name="organization-audit-events"),
    path("plans/", PlanCatalogView.as_view(), name="plan-catalog"),
    path("organizations/<int:organization_id>/subscription/", OrganizationSubscriptionView.as_view(), name="organization-subscription"),
    path("organizations/<int:organization_id>/subscription/events/", OrganizationSubscriptionEventListView.as_view(), name="organization-subscription-events"),
]
