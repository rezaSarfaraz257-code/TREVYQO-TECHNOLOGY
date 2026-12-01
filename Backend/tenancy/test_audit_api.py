from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AuditEvent, Membership, Organization

User = get_user_model()


class OrganizationAuditHistoryAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="audit-owner@example.com",
            email="audit-owner@example.com",
            password="Safe-Unique-Password-401!",
        )
        self.admin = User.objects.create_user(
            username="audit-admin@example.com",
            email="audit-admin@example.com",
            password="Safe-Unique-Password-402!",
        )
        self.member = User.objects.create_user(
            username="audit-member@example.com",
            email="audit-member@example.com",
            password="Safe-Unique-Password-403!",
        )
        self.outsider = User.objects.create_user(
            username="audit-outsider@example.com",
            email="audit-outsider@example.com",
            password="Safe-Unique-Password-404!",
        )
        self.organization = Organization.objects.create(
            name="Audit Tenant", slug="audit-tenant", created_by=self.owner
        )
        for user, role in (
            (self.owner, Membership.Role.OWNER),
            (self.admin, Membership.Role.ADMIN),
            (self.member, Membership.Role.MEMBER),
        ):
            Membership.objects.create(organization=self.organization, user=user, role=role)
        self.event = AuditEvent.objects.create(
            organization=self.organization,
            actor=self.owner,
            action="membership.role_changed",
            target_type="membership",
            target_id="42",
            metadata={"from": "member", "to": "admin"},
        )
        self.url = f"/api/v1/organizations/{self.organization.pk}/audit-events/"

    def test_owner_and_admin_can_read_paginated_audit_history(self):
        for user in (self.owner, self.admin):
            self.client.force_authenticate(user=user)
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["count"], 1)
            self.assertEqual(response.data["results"][0]["action"], "membership.role_changed")
            self.assertEqual(response.data["results"][0]["actor_id"], self.owner.pk)

    def test_member_cannot_read_audit_history(self):
        self.client.force_authenticate(user=self.member)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_non_member_cannot_read_another_tenants_audit_history(self):
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_unknown_organization_returns_not_found(self):
        self.client.force_authenticate(user=self.owner)
        self.assertEqual(
            self.client.get("/api/v1/organizations/999999/audit-events/").status_code,
            404,
        )
