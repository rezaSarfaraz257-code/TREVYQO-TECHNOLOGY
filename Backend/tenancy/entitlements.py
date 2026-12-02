from django.utils import timezone

from .models import Membership, Subscription


def organization_entitlements(organization):
    """Return effective entitlements; uncertain subscription state fails closed."""
    try:
        subscription = organization.subscription
    except Subscription.DoesNotExist:
        return {}

    # Active/trialing without a bounded billing period is ambiguous: do not
    # grant indefinite access when provider synchronization or lifecycle data
    # is incomplete.
    if subscription.status not in {Subscription.Status.ACTIVE, Subscription.Status.TRIALING}:
        return {}
    if subscription.current_period_end is None or subscription.current_period_end <= timezone.now():
        return {}

    entitlements = subscription.plan.entitlements
    return entitlements if subscription.plan.is_active and isinstance(entitlements, dict) else {}


def feature_enabled(organization, feature):
    """A feature is enabled only by an explicit boolean true in the active plan."""
    features = organization_entitlements(organization).get("features", {})
    return isinstance(features, dict) and features.get(feature) is True


def within_usage_limit(organization, limit_name, current_usage):
    """Check an externally measured usage count against an explicit numeric limit."""
    entitlements = organization_entitlements(organization)
    limits = entitlements.get("limits", {})
    if not isinstance(limits, dict):
        return False
    limit = limits.get(limit_name)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        return False
    return isinstance(current_usage, int) and not isinstance(current_usage, bool) and 0 <= current_usage < limit


def user_role(organization, user):
    return Membership.objects.filter(
        organization=organization, user=user
    ).values_list("role", flat=True).first()
