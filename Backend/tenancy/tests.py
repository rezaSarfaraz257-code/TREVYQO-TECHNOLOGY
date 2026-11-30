from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AuditEvent, Membership, Organization, Workspace

User = get_user_model()


class TenantBoundaryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username="owner@example.com", email="owner@example.com", password="Safe-Unique-Password-91!")
        self.other = User.objects.create_user(username="other@example.com", email="other@example.com", password="Safe-Unique-Password-92!")
        self.organization = Organization.objects.create(name="Owner Org", slug="owner-org", created_by=self.owner)
        Membership.objects.create(organization=self.organization, user=self.owner, role=Membership.Role.OWNER)
        self.workspace = Workspace.objects.create(organization=self.organization, name="Private", slug="private")

    def test_organization_and_workspace_lists_are_membership_scoped(self):
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get("/api/v1/organizations/").data["results"], [])
        response = self.client.get("/api/v1/workspaces/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])

    def test_non_member_cannot_create_workspace_in_another_tenant(self):
        self.client.force_authenticate(user=self.other)
        response = self.client.post("/api/v1/workspaces/", {
            "organization": self.organization.id, "name": "Intrusion", "slug": "intrusion",
        }, format="json")
        self.assertIn(response.status_code, {400, 404})
        self.assertFalse(Workspace.objects.filter(slug="intrusion").exists())

    def test_member_role_cannot_create_workspace(self):
        member = User.objects.create_user(username="member@example.com", email="member@example.com", password="Safe-Unique-Password-93!")
        Membership.objects.create(organization=self.organization, user=member, role=Membership.Role.MEMBER)
        self.client.force_authenticate(user=member)
        response = self.client.post("/api/v1/workspaces/", {
            "organization": self.organization.id, "name": "Denied", "slug": "denied",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Workspace.objects.filter(organization=self.organization, slug="denied").exists())

    def test_admin_can_create_workspace_and_audit_event_is_written(self):
        admin = User.objects.create_user(username="admin@example.com", email="admin@example.com", password="Safe-Unique-Password-94!")
        Membership.objects.create(organization=self.organization, user=admin, role=Membership.Role.ADMIN)
        self.client.force_authenticate(user=admin)
        response = self.client.post("/api/v1/workspaces/", {
            "organization": self.organization.id, "name": "Admin Space", "slug": "admin-space",
        }, format="json")
        self.assertEqual(response.status_code, 201)
        workspace = Workspace.objects.get(organization=self.organization, slug="admin-space")
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization, actor=admin, action="workspace.created",
            target_id=str(workspace.pk),
        ).exists())

    def test_organization_creation_assigns_owner_and_audit_event_atomically(self):
        self.client.force_authenticate(user=self.other)
        response = self.client.post("/api/v1/organizations/", {
            "name": "New Team", "slug": "new-team",
        }, format="json")
        self.assertEqual(response.status_code, 201)
        organization = Organization.objects.get(slug="new-team")
        self.assertTrue(Membership.objects.filter(
            organization=organization, user=self.other, role=Membership.Role.OWNER
        ).exists())
        self.assertTrue(AuditEvent.objects.filter(
            organization=organization, actor=self.other, action="organization.created"
        ).exists())

    def test_audit_events_are_immutable(self):
        event = AuditEvent.objects.create(organization=self.organization, action="test")
        event.action = "tampered"
        with self.assertRaises(Exception):
            event.save()
        with self.assertRaises(Exception):
            event.delete()
        with self.assertRaises(Exception):
            AuditEvent.objects.filter(pk=event.pk).update(action="bulk-tampered")
        with self.assertRaises(Exception):
            AuditEvent.objects.filter(pk=event.pk).delete()
