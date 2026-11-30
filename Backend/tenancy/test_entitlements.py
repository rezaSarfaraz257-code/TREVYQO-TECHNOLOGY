from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .entitlements import feature_enabled, organization_entitlements, within_usage_limit
from .models import Membership, Organization, Plan, Subscription

User = get_user_model()


class EntitlementTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username="saas@example.com", email="saas@example.com", password="Safe-Unique-Password-91!")
        self.organization = Organization.objects.create(name="SaaS", slug="saas", created_by=user)
        Membership.objects.create(organization=self.organization, user=user, role=Membership.Role.OWNER)
        self.plan = Plan.objects.create(code="starter", name="Starter", entitlements={
            "features": {"custom_domain": True},
            "limits": {"seats": 5},
        })

    def test_missing_or_inactive_subscription_fails_closed(self):
        self.assertEqual(organization_entitlements(self.organization), {})
        Subscription.objects.create(organization=self.organization, plan=self.plan, status=Subscription.Status.PAST_DUE)
        self.assertFalse(feature_enabled(self.organization, "custom_domain"))

    def test_expired_subscription_period_fails_closed(self):
        Subscription.objects.create(
            organization=self.organization, plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() - timedelta(seconds=1),
        )
        self.assertFalse(feature_enabled(self.organization, "custom_domain"))
        self.assertFalse(within_usage_limit(self.organization, "seats", 0))

    def test_missing_subscription_period_end_fails_closed(self):
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=None,
        )
        self.assertEqual(organization_entitlements(self.organization), {})
        self.assertFalse(feature_enabled(self.organization, "custom_domain"))
        self.assertFalse(within_usage_limit(self.organization, "seats", 0))

    def test_active_plan_feature_and_usage_entitlements(self):
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=30),
        )
        self.assertTrue(feature_enabled(self.organization, "custom_domain"))
        self.assertFalse(feature_enabled(self.organization, "unknown_feature"))
        self.assertTrue(within_usage_limit(self.organization, "seats", 4))
        self.assertFalse(within_usage_limit(self.organization, "seats", 5))
        self.assertFalse(within_usage_limit(self.organization, "unknown_limit", 0))

    def test_boolean_values_are_not_accepted_as_usage_counts(self):
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=30),
        )
        self.assertFalse(within_usage_limit(self.organization, "seats", True))


    def test_trialing_subscription_is_bounded_by_trial_period(self):
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.TRIALING,
            current_period_end=timezone.now() + timedelta(days=2),
        )
        self.assertTrue(feature_enabled(self.organization, "custom_domain"))

    def test_inactive_plan_never_grants_entitlements(self):
        self.plan.is_active = False
        self.plan.save(update_fields=["is_active"])
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=30),
        )
        self.assertEqual(organization_entitlements(self.organization), {})
        self.assertFalse(feature_enabled(self.organization, "custom_domain"))

    def test_malformed_entitlement_shapes_fail_closed(self):
        self.plan.entitlements = ["not", "a", "mapping"]
        self.plan.save(update_fields=["entitlements"])
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=30),
        )
        self.assertEqual(organization_entitlements(self.organization), {})
        self.assertFalse(feature_enabled(self.organization, "custom_domain"))
        self.assertFalse(within_usage_limit(self.organization, "seats", 0))

    def test_usage_limits_reject_negative_counts_and_boolean_limits(self):
        self.plan.entitlements = {
            "features": {"custom_domain": True},
            "limits": {"seats": True},
        }
        self.plan.save(update_fields=["entitlements"])
        Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=30),
        )
        self.assertFalse(within_usage_limit(self.organization, "seats", 0))
        self.assertFalse(within_usage_limit(self.organization, "seats", -1))
