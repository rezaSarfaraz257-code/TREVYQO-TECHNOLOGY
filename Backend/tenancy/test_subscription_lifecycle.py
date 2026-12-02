from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import AuditEvent, Membership, Organization, Plan, Subscription, SubscriptionEvent
from .subscription_services import transition_subscription

User = get_user_model()


class SubscriptionLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="subscription-owner@example.com",
            email="subscription-owner@example.com",
            password="Safe-Unique-Password-301!",
        )
        self.member = User.objects.create_user(
            username="subscription-member@example.com",
            email="subscription-member@example.com",
            password="Safe-Unique-Password-302!",
        )
        self.outsider = User.objects.create_user(
            username="subscription-outsider@example.com",
            email="subscription-outsider@example.com",
            password="Safe-Unique-Password-303!",
        )
        self.organization = Organization.objects.create(
            name="Subscription Org", slug="subscription-org", created_by=self.owner
        )
        Membership.objects.create(
            organization=self.organization, user=self.owner, role=Membership.Role.OWNER
        )
        Membership.objects.create(
            organization=self.organization, user=self.member, role=Membership.Role.MEMBER
        )
        self.plan = Plan.objects.create(
            code="subscription-starter",
            name="Starter",
            monthly_price_minor_units=900,
            currency="USD",
            entitlements={"features": {"exports": True}, "limits": {"seats": 3}},
        )
        self.premium = Plan.objects.create(
            code="subscription-pro",
            name="Pro",
            monthly_price_minor_units=1900,
            currency="USD",
            entitlements={"features": {"exports": True, "sso": True}},
        )
        self.inactive = Plan.objects.create(
            code="subscription-legacy", name="Legacy", is_active=False
        )
        self.subscription = Subscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status=Subscription.Status.INCOMPLETE,
            billing_provider="manual",
            provider_customer_id="private-customer-reference",
            provider_subscription_id="private-subscription-reference",
        )

    def test_lifecycle_transition_is_atomic_and_audited(self):
        period_end = timezone.now() + timedelta(days=30)
        event = transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.TRIALING,
            actor=self.owner,
            source=SubscriptionEvent.Source.SYSTEM,
            current_period_end=period_end,
            event_type="subscription.trial_started",
        )
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, Subscription.Status.TRIALING)
        self.assertEqual(event.from_status, Subscription.Status.INCOMPLETE)
        self.assertEqual(event.to_status, Subscription.Status.TRIALING)
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization,
            action="subscription.lifecycle_changed",
            target_id=str(self.subscription.pk),
        ).exists())

    def test_active_and_trialing_require_future_billing_period(self):
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.ACTIVE,
            )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.TRIALING,
                current_period_end=timezone.now() - timedelta(seconds=1),
            )
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, Subscription.Status.INCOMPLETE)

    def test_invalid_transition_is_rejected(self):
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.EXPIRED,
            )
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, Subscription.Status.INCOMPLETE)

    def test_canceled_subscription_cannot_be_reactivated(self):
        transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
        )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.ACTIVE,
                current_period_end=timezone.now() + timedelta(days=5),
            )

    def test_idempotency_key_returns_existing_event_without_duplicate_audit(self):
        key = "provider-event-unique-001"
        first = transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
            idempotency_key=key,
            event_type="provider.subscription_canceled",
            source=SubscriptionEvent.Source.PROVIDER,
        )
        second = transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
            idempotency_key=key,
            event_type="provider.subscription_canceled",
            source=SubscriptionEvent.Source.PROVIDER,
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            SubscriptionEvent.objects.filter(
                organization=self.organization, idempotency_key=key
            ).count(),
            1,
        )
        self.assertEqual(
            AuditEvent.objects.filter(
                organization=self.organization, action="subscription.lifecycle_changed"
            ).count(),
            1,
        )

    def test_idempotency_key_cannot_be_reused_for_another_event(self):
        transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
            idempotency_key="same-key",
            event_type="provider.subscription_canceled",
        )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.CANCELED,
                idempotency_key="same-key",
                event_type="provider.invoice_paid",
            )


    def test_idempotency_key_rejects_a_different_transition_payload(self):
        transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
            idempotency_key="payload-key",
            event_type="provider.subscription_updated",
        )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.INCOMPLETE,
                idempotency_key="payload-key",
                event_type="provider.subscription_updated",
            )

    def test_idempotency_key_rejects_changed_metadata_and_period(self):
        period_end = timezone.now() + timedelta(days=10)
        transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
            idempotency_key="strict-payload-key",
            event_type="provider.subscription_updated",
            current_period_end=period_end,
            metadata={"reason_code": "customer_request"},
        )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.CANCELED,
                idempotency_key="strict-payload-key",
                event_type="provider.subscription_updated",
                current_period_end=period_end + timedelta(days=1),
                metadata={"reason_code": "customer_request"},
            )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.CANCELED,
                idempotency_key="strict-payload-key",
                event_type="provider.subscription_updated",
                current_period_end=period_end,
                metadata={"reason_code": "duplicate_delivery"},
            )

    def test_inactive_plan_cannot_be_assigned(self):
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.INCOMPLETE,
                new_plan=self.inactive,
            )


    def test_event_metadata_rejects_sensitive_or_unbounded_values(self):
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.CANCELED,
                metadata={"api_key": "must-not-be-stored"},
            )
        with self.assertRaises(ValidationError):
            transition_subscription(
                organization_id=self.organization.pk,
                new_status=Subscription.Status.CANCELED,
                metadata={"nested": {"provider": "payload"}},
            )
        self.assertEqual(SubscriptionEvent.objects.count(), 0)

    def test_subscription_events_are_immutable(self):
        event = transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
        )
        event.event_type = "tampered"
        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()
        with self.assertRaises(ValidationError):
            SubscriptionEvent.objects.filter(pk=event.pk).update(event_type="tampered")
        with self.assertRaises(ValidationError):
            SubscriptionEvent.objects.filter(pk=event.pk).delete()

    def test_plan_catalog_only_lists_active_plans(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.get("/api/v1/plans/")
        self.assertEqual(response.status_code, 200)
        codes = [item["code"] for item in response.data["results"]]
        self.assertIn(self.plan.code, codes)
        self.assertNotIn(self.inactive.code, codes)

    def test_subscription_details_are_owner_admin_only_and_hide_provider_ids(self):
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(
            self.client.get(f"/api/v1/organizations/{self.organization.pk}/subscription/").status_code,
            404,
        )
        self.client.force_authenticate(user=self.member)
        self.assertEqual(
            self.client.get(f"/api/v1/organizations/{self.organization.pk}/subscription/").status_code,
            403,
        )
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(
            f"/api/v1/organizations/{self.organization.pk}/subscription/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("provider_customer_id", response.data)
        self.assertNotIn("provider_subscription_id", response.data)

    def test_subscription_history_is_tenant_scoped_and_admin_only(self):
        transition_subscription(
            organization_id=self.organization.pk,
            new_status=Subscription.Status.CANCELED,
        )
        url = f"/api/v1/organizations/{self.organization.pk}/subscription/events/"
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_authenticate(user=self.member)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertNotIn("metadata", response.data["results"][0])
        self.assertNotIn("idempotency_key", response.data["results"][0])
