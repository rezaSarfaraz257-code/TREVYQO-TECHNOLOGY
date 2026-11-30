from django.urls import path

from .views import OrganizationListCreateView, WorkspaceListCreateView

urlpatterns = [
    path("organizations/", OrganizationListCreateView.as_view(), name="organization-list-create"),
    path("workspaces/", WorkspaceListCreateView.as_view(), name="workspace-list-create"),
]
