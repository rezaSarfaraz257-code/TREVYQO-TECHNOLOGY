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


class MembershipLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="lifecycle-owner@example.com",
            email="lifecycle-owner@example.com",
            password="Safe-Unique-Password-101!",
        )
        self.member_user = User.objects.create_user(
            username="lifecycle-member@example.com",
            email="lifecycle-member@example.com",
            password="Safe-Unique-Password-102!",
        )
        self.outsider = User.objects.create_user(
            username="lifecycle-outsider@example.com",
            email="lifecycle-outsider@example.com",
            password="Safe-Unique-Password-103!",
        )
        self.organization = Organization.objects.create(
            name="Lifecycle Org", slug="lifecycle-org", created_by=self.owner
        )
        self.owner_membership = Membership.objects.create(
            organization=self.organization, user=self.owner, role=Membership.Role.OWNER
        )
        self.member_membership = Membership.objects.create(
            organization=self.organization, user=self.member_user, role=Membership.Role.MEMBER
        )
        self.url = f"/api/v1/organizations/{self.organization.pk}/memberships/"

    def test_member_can_list_memberships_but_outsider_cannot(self):
        self.client.force_authenticate(user=self.member_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 2)

        self.client.force_authenticate(user=self.outsider)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_only_owner_can_change_membership_role_and_audit_is_written(self):
        self.client.force_authenticate(user=self.member_user)
        response = self.client.patch(
            f"{self.url}{self.member_membership.pk}/", {"role": Membership.Role.ADMIN}, format="json"
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            f"{self.url}{self.member_membership.pk}/", {"role": Membership.Role.ADMIN}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.member_membership.refresh_from_db()
        self.assertEqual(self.member_membership.role, Membership.Role.ADMIN)
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization,
            actor=self.owner,
            action="membership.role_changed",
            target_id=str(self.member_membership.pk),
        ).exists())

    def test_last_owner_cannot_be_demoted_or_removed(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            f"{self.url}{self.owner_membership.pk}/", {"role": Membership.Role.MEMBER}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.owner_membership.refresh_from_db()
        self.assertEqual(self.owner_membership.role, Membership.Role.OWNER)

        response = self.client.delete(f"{self.url}{self.owner_membership.pk}/")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Membership.objects.filter(pk=self.owner_membership.pk).exists())

    def test_owner_can_remove_member_and_audit_is_written(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.delete(f"{self.url}{self.member_membership.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Membership.objects.filter(pk=self.member_membership.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization,
            actor=self.owner,
            action="membership.removed",
            target_id=str(self.member_membership.pk),
        ).exists())

    def test_role_endpoint_rejects_owner_assignment(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            f"{self.url}{self.member_membership.pk}/", {"role": Membership.Role.OWNER}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.member_membership.refresh_from_db()
        self.assertEqual(self.member_membership.role, Membership.Role.MEMBER)


    def test_membership_patch_rejects_uneditable_fields(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            f"{self.url}{self.member_membership.pk}/",
            {"user": self.outsider.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.member_membership.refresh_from_db()
        self.assertEqual(self.member_membership.user_id, self.member_user.pk)

    def test_membership_mutation_for_unknown_organization_returns_not_found(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            f"/api/v1/organizations/999999/memberships/{self.member_membership.pk}/",
            {"role": Membership.Role.ADMIN},
            format="json",
        )
        self.assertEqual(response.status_code, 404)


class WorkspaceLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="workspace-owner@example.com", email="workspace-owner@example.com",
            password="Safe-Unique-Password-201!",
        )
        self.admin = User.objects.create_user(
            username="workspace-admin@example.com", email="workspace-admin@example.com",
            password="Safe-Unique-Password-202!",
        )
        self.member = User.objects.create_user(
            username="workspace-member@example.com", email="workspace-member@example.com",
            password="Safe-Unique-Password-203!",
        )
        self.outsider = User.objects.create_user(
            username="workspace-outsider@example.com", email="workspace-outsider@example.com",
            password="Safe-Unique-Password-204!",
        )
        self.organization = Organization.objects.create(
            name="Workspace Lifecycle", slug="workspace-lifecycle", created_by=self.owner,
        )
        Membership.objects.create(
            organization=self.organization, user=self.owner, role=Membership.Role.OWNER,
        )
        Membership.objects.create(
            organization=self.organization, user=self.admin, role=Membership.Role.ADMIN,
        )
        Membership.objects.create(
            organization=self.organization, user=self.member, role=Membership.Role.MEMBER,
        )
        self.workspace = Workspace.objects.create(
            organization=self.organization, name="Initial", slug="initial",
        )
        self.url = f"/api/v1/workspaces/{self.workspace.pk}/"

    def test_member_can_read_but_cannot_update_or_delete_workspace(self):
        self.client.force_authenticate(user=self.member)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.patch(self.url, {"name": "Changed"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(self.url).status_code, 403)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name, "Initial")

    def test_outsider_cannot_retrieve_workspace(self):
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_admin_can_update_workspace_and_audit_is_written(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.patch(self.url, {"name": "Renamed"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name, "Renamed")
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization, actor=self.admin,
            action="workspace.updated", target_id=str(self.workspace.pk),
        ).exists())

    def test_workspace_cannot_be_moved_to_another_organization(self):
        other_org = Organization.objects.create(
            name="Other", slug="workspace-other", created_by=self.owner,
        )
        Membership.objects.create(
            organization=other_org, user=self.owner, role=Membership.Role.OWNER,
        )
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            self.url, {"organization": other_org.pk}, format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.organization_id, self.organization.pk)

    def test_owner_can_delete_workspace_and_audit_is_written(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Workspace.objects.filter(pk=self.workspace.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(
            organization=self.organization, actor=self.owner,
            action="workspace.deleted", target_id=str(self.workspace.pk),
        ).exists())
