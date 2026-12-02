from rest_framework import generics, permissions
from rest_framework.exceptions import NotFound, PermissionDenied

from .models import Membership, Plan, Subscription, SubscriptionEvent
from .subscription_serializers import (
    OrganizationSubscriptionSerializer,
    PlanCatalogSerializer,
    SubscriptionEventSerializer,
)


class PlanCatalogView(generics.ListAPIView):
    """Authenticated read-only catalog; inactive plans are never advertised."""

    serializer_class = PlanCatalogSerializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = Plan.objects.filter(is_active=True).order_by("monthly_price_minor_units", "name", "id")


class OrganizationSubscriptionView(generics.RetrieveAPIView):
    serializer_class = OrganizationSubscriptionSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_url_kwarg = "organization_id"

    def get_object(self):
        organization_id = self.kwargs["organization_id"]
        membership = Membership.objects.filter(
            organization_id=organization_id, user=self.request.user
        ).select_related("organization").first()
        if membership is None:
            raise NotFound("Organization not found.")
        if membership.role not in {Membership.Role.OWNER, Membership.Role.ADMIN}:
            raise PermissionDenied("Administrator privileges are required to view subscription details.")
        subscription = Subscription.objects.filter(
            organization_id=organization_id
        ).select_related("plan").first()
        if subscription is None:
            raise NotFound("Subscription not found.")
        return subscription


class OrganizationSubscriptionEventListView(generics.ListAPIView):
    serializer_class = SubscriptionEventSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        organization_id = self.kwargs["organization_id"]
        membership = Membership.objects.filter(
            organization_id=organization_id, user=self.request.user
        ).first()
        if membership is None:
            raise NotFound("Organization not found.")
        if membership.role not in {Membership.Role.OWNER, Membership.Role.ADMIN}:
            raise PermissionDenied("Administrator privileges are required to view subscription history.")
        return SubscriptionEvent.objects.filter(
            organization_id=organization_id
        ).select_related("from_plan", "to_plan").order_by("-created_at", "-id")
