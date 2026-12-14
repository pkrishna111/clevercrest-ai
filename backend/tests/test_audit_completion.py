"""Comprehensive verification test suite for Batch 3: Audit System Completion.

Covers:
1. Actor attribution (no hardcoded 'Manager' or None user ID).
2. Resource attribution (non-null IDs, proper resource_name and outcome).
3. Access Request resource attribution (resource_type='access_request', resource_id=req.id).
4. Collection creation non-null resource_id.
5. Organization, Department, Member, Invitation, Document, and Approval audit events.
6. Audit transactional safety and rollback behavior.
7. Audit log RBAC and cross-tenant organization isolation.
"""

from datetime import datetime, timezone
import io
import unittest
import uuid
from unittest.mock import patch

from sqlalchemy import select

from app.models.access_request import AccessRequest, AccessRequestStatus
from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User, UserStatus
from app.services import (
    access_request_service,
    approval_service,
    collection_service,
    department_service,
    document_service,
    invitation_service,
    members_service,
    organization_service,
)
from tests.members_test_support import (
    OrganizationApiTestCase,
    SEND_INVITATION_EMAIL,
)


class AuditCompletionBatch3Tests(OrganizationApiTestCase):
    """Test suite for complete Batch 3 audit requirements."""

    def _create_user_with_name(
        self,
        first_name: str,
        last_name: str,
        email: str,
    ) -> User:
        user = User(
            email=email,
            first_name=first_name,
            last_name=last_name,
            is_email_verified=True,
            status=UserStatus.ACTIVE,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def _create_owner_with_name(
        self,
        organization: Organization,
        first_name: str,
        last_name: str,
        email: str,
    ) -> tuple[User, OrganizationMembership]:
        user = self._create_user_with_name(first_name, last_name, email)
        mem = self._create_membership(
            user=user,
            organization=organization,
            role_name="owner",
            legacy_role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        return user, mem

    def _create_admin_with_name(
        self,
        organization: Organization,
        first_name: str,
        last_name: str,
        email: str,
    ) -> tuple[User, OrganizationMembership]:
        user = self._create_user_with_name(first_name, last_name, email)
        mem = self._create_membership(
            user=user,
            organization=organization,
            role_name="admin",
            legacy_role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        return user, mem

    def _create_member_with_name(
        self,
        organization: Organization,
        first_name: str,
        last_name: str,
        email: str,
    ) -> tuple[User, OrganizationMembership]:
        user = self._create_user_with_name(first_name, last_name, email)
        mem = self._create_membership(
            user=user,
            organization=organization,
            role_name="member",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        return user, mem

    # -------------------------------------------------------------------------
    # 1. Collection Lifecycle Audit Attribution
    # -------------------------------------------------------------------------
    def test_collection_lifecycle_audit_attribution(self) -> None:
        """Verify collection creation, update, sharing, unsharing, and deletion audit attribution."""
        org = self._create_organization("Audit Coll Org")
        owner, owner_mem = self._create_owner_with_name(org, "Alice", "Owner", "alice.coll@example.com")
        dept = department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Coll Dept",
            current_user_id=owner.id,
        )

        # 1. Create collection
        coll = collection_service.create_collection(
            self.db,
            organization_id=org.id,
            name="Policy Handbook",
            description="Official policies",
            owner_id=owner.id,
            department_id=dept.id,
            current_user_id=owner.id,
        )
        self.assertIsNotNone(coll.id)

        audit_create = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "collection.created",
            )
        )
        self.assertIsNotNone(audit_create)
        self.assertEqual(audit_create.actor_user_id, owner.id)
        self.assertEqual(audit_create.actor_name, "Alice Owner")
        self.assertEqual(audit_create.resource_type, "collection")
        self.assertEqual(audit_create.resource_id, str(coll.id))
        self.assertNotEqual(audit_create.resource_id, "None")
        self.assertEqual(audit_create.resource_name, "Policy Handbook")
        self.assertEqual(audit_create.outcome, "success")

        # 2. Update collection
        coll = collection_service.update_collection(
            self.db,
            collection=coll,
            fields_set={"description"},
            description="Updated description",
            current_user_id=owner.id,
        )
        audit_update = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "collection.updated",
            )
        )
        self.assertIsNotNone(audit_update)
        self.assertEqual(audit_update.actor_user_id, owner.id)
        self.assertEqual(audit_update.actor_name, "Alice Owner")
        self.assertEqual(audit_update.resource_name, "Policy Handbook")

        # 3. Share collection
        dept2 = department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Second Dept",
            current_user_id=owner.id,
        )
        share = collection_service.share_collection_with_department(
            self.db,
            organization_id=org.id,
            collection_id=coll.id,
            department_id=dept2.id,
            created_by_user_id=owner.id,
        )
        audit_share = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "collection.shared",
            )
        )
        self.assertIsNotNone(audit_share)
        self.assertEqual(audit_share.actor_user_id, owner.id)
        self.assertEqual(audit_share.actor_name, "Alice Owner")
        self.assertEqual(audit_share.resource_name, "Policy Handbook")

        # 4. Revoke collection share
        collection_service.revoke_collection_share(
            self.db,
            organization_id=org.id,
            collection_id=coll.id,
            department_id=dept2.id,
            current_user_id=owner.id,
        )
        audit_unshare = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "collection.unshared",
            )
        )
        self.assertIsNotNone(audit_unshare)
        self.assertEqual(audit_unshare.actor_user_id, owner.id)
        self.assertEqual(audit_unshare.actor_name, "Alice Owner")
        self.assertEqual(audit_unshare.resource_name, "Policy Handbook")

        # 5. Delete collection
        collection_service.delete_collection(
            self.db,
            organization_id=org.id,
            collection_id=coll.id,
            cascade=True,
            current_user_id=owner.id,
        )
        audit_del = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "collection.deleted",
            )
        )
        self.assertIsNotNone(audit_del)
        self.assertEqual(audit_del.actor_user_id, owner.id)
        self.assertEqual(audit_del.actor_name, "Alice Owner")
        self.assertEqual(audit_del.resource_name, "Policy Handbook")
        self.assertEqual(audit_del.resource_id, str(coll.id))

    # -------------------------------------------------------------------------
    # 2. Access Request Resource Attribution
    # -------------------------------------------------------------------------
    def test_access_request_audit_attribution(self) -> None:
        """Verify access request events have resource_type='access_request' and resource_id=req.id."""
        org = self._create_organization("Audit AR Org")
        admin, admin_mem = self._create_admin_with_name(org, "Bob", "Admin", "bob.ar@example.com")
        member, member_mem = self._create_member_with_name(org, "Carol", "Member", "carol.ar@example.com")

        dept = department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Confidential Dept",
            current_user_id=admin.id,
        )
        coll = collection_service.create_collection(
            self.db,
            organization_id=org.id,
            name="Secret Files",
            department_id=dept.id,
            current_user_id=admin.id,
        )

        # 1. Create access request
        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=member_mem,
            collection_id=coll.id,
            reason="Need access for financial audit",
        )

        audit_create = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "access_request.created",
            )
        )
        self.assertIsNotNone(audit_create)
        self.assertEqual(audit_create.actor_user_id, member.id)
        self.assertEqual(audit_create.actor_name, "Carol Member")
        self.assertEqual(audit_create.resource_type, "access_request")
        self.assertEqual(audit_create.resource_id, str(req.id))
        self.assertEqual(audit_create.resource_name, "Secret Files")
        self.assertEqual(audit_create.outcome, "submitted")

        # 2. Approve access request
        access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=admin_mem,
            decision="approved",
            review_comment="Approved for Carol",
        )

        audit_app = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "access_request.approved",
            )
        )
        self.assertIsNotNone(audit_app)
        self.assertEqual(audit_app.actor_user_id, admin.id)
        self.assertEqual(audit_app.actor_name, "Bob Admin")
        self.assertEqual(audit_app.resource_type, "access_request")
        self.assertEqual(audit_app.resource_id, str(req.id))
        self.assertEqual(audit_app.resource_name, "Secret Files")
        self.assertEqual(audit_app.outcome, "approved")

        # 3. Revoke access request
        access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=admin_mem,
            decision="revoked",
            review_comment="Audit project ended",
        )

        audit_rev = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "access_request.revoked",
            )
        )
        self.assertIsNotNone(audit_rev)
        self.assertEqual(audit_rev.actor_user_id, admin.id)
        self.assertEqual(audit_rev.actor_name, "Bob Admin")
        self.assertEqual(audit_rev.resource_type, "access_request")
        self.assertEqual(audit_rev.resource_id, str(req.id))
        self.assertEqual(audit_rev.resource_name, "Secret Files")
        self.assertEqual(audit_rev.outcome, "revoked")

    # -------------------------------------------------------------------------
    # 3. Department Lifecycle and Membership Audit Attribution
    # -------------------------------------------------------------------------
    def test_department_lifecycle_audit(self) -> None:
        """Verify department created, updated, status changed, and membership operations."""
        org = self._create_organization("Audit Dept Org")
        admin, admin_mem = self._create_admin_with_name(org, "David", "Director", "david.dept@example.com")
        member, member_mem = self._create_member_with_name(org, "Eve", "Engineer", "eve.dept@example.com")

        # 1. Create department
        dept = department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Engineering",
            description="Core engineering",
            current_user_id=admin.id,
        )
        audit_create = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.created",
            )
        )
        self.assertIsNotNone(audit_create)
        self.assertEqual(audit_create.actor_user_id, admin.id)
        self.assertEqual(audit_create.actor_name, "David Director")
        self.assertEqual(audit_create.resource_type, "department")
        self.assertEqual(audit_create.resource_id, str(dept.id))
        self.assertEqual(audit_create.resource_name, "Engineering")

        # 2. Update department
        dept = department_service.update_department(
            self.db,
            department=dept,
            fields_set=frozenset(["description"]),
            description="Updated engineering description",
            current_user_id=admin.id,
        )
        audit_update = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.updated",
            )
        )
        self.assertIsNotNone(audit_update)
        self.assertEqual(audit_update.actor_name, "David Director")
        self.assertEqual(audit_update.resource_name, "Engineering")

        # 3. Add department member
        dept_mem = department_service.add_department_member(
            self.db,
            organization_id=org.id,
            department_id=dept.id,
            organization_membership_id=member_mem.id,
            current_user_id=admin.id,
        )
        audit_add = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.member_added",
            )
        )
        self.assertIsNotNone(audit_add)
        self.assertEqual(audit_add.actor_name, "David Director")
        self.assertEqual(audit_add.actor_user_id, admin.id)
        self.assertEqual(audit_add.resource_name, "Engineering")
        self.assertIn("Eve Engineer", audit_add.details or "")

        # 4. Set primary department
        department_service.set_primary_department(
            self.db,
            organization_id=org.id,
            department_id=dept.id,
            organization_membership_id=member_mem.id,
            current_user_id=admin.id,
        )
        audit_primary = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.primary_set",
            )
        )
        self.assertIsNotNone(audit_primary)
        self.assertEqual(audit_primary.actor_name, "David Director")
        self.assertEqual(audit_primary.resource_name, "Engineering")

        # 5. Remove department member
        department_service.remove_department_member(
            self.db,
            organization_id=org.id,
            department_id=dept.id,
            membership_id=member_mem.id,
            current_user_id=admin.id,
        )
        audit_remove = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.member_removed",
            )
        )
        self.assertIsNotNone(audit_remove)
        self.assertEqual(audit_remove.actor_name, "David Director")
        self.assertEqual(audit_remove.resource_name, "Engineering")

        # 6. Status transition
        dept, changed = department_service.transition_department_status(
            self.db,
            department=dept,
            requested_status=DepartmentStatus.INACTIVE,
            current_user_id=admin.id,
        )
        audit_status = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "department.status_changed",
            )
        )
        self.assertIsNotNone(audit_status)
        self.assertEqual(audit_status.actor_name, "David Director")
        self.assertEqual(audit_status.resource_name, "Engineering")

    # -------------------------------------------------------------------------
    # 4. Member Management and Invitation Audit Attribution
    # -------------------------------------------------------------------------
    def test_member_and_invitation_audit(self) -> None:
        """Verify member role, status, department, and invitation lifecycle audit events."""
        org = self._create_organization("Audit Mem Org")
        owner, owner_mem = self._create_owner_with_name(org, "Fiona", "Founder", "fiona.mem@example.com")
        member, member_mem = self._create_member_with_name(org, "George", "Guest", "george.mem@example.com")

        # 1. Member role updated
        admin_role = self._ensure_system_role(org, "admin")
        members_service.update_member_role(
            self.db,
            organization_id=org.id,
            actor_membership=owner_mem,
            membership_id=member_mem.id,
            role_id=admin_role.id,
        )
        audit_role = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "member.role_updated",
            )
        )
        self.assertIsNotNone(audit_role)
        self.assertEqual(audit_role.actor_name, "Fiona Founder")
        self.assertEqual(audit_role.resource_type, "member")
        self.assertEqual(audit_role.resource_name, "George Guest")

        # 2. Member status updated
        members_service.update_member_status(
            self.db,
            organization_id=org.id,
            actor_membership=owner_mem,
            membership_id=member_mem.id,
            status=OrganizationMembershipStatus.SUSPENDED,
        )
        audit_status = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "member.status_updated",
            )
        )
        self.assertIsNotNone(audit_status)
        self.assertEqual(audit_status.actor_name, "Fiona Founder")
        self.assertEqual(audit_status.resource_name, "George Guest")

        # 3. Member department assigned
        dept = department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Marketing",
            current_user_id=owner.id,
        )
        # Reactivate George before assigning department
        members_service.update_member_status(
            self.db,
            organization_id=org.id,
            actor_membership=owner_mem,
            membership_id=member_mem.id,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        members_service.set_member_department(
            self.db,
            organization_id=org.id,
            membership_id=member_mem.id,
            department_id=dept.id,
            current_user_id=owner.id,
        )
        audit_dept = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "member.department_assigned",
            )
        )
        self.assertIsNotNone(audit_dept)
        self.assertEqual(audit_dept.actor_name, "Fiona Founder")
        self.assertEqual(audit_dept.actor_user_id, owner.id)
        self.assertEqual(audit_dept.resource_name, "George Guest")

        # 4. Invitation created, revoked, accepted
        with patch(SEND_INVITATION_EMAIL):
            inv = invitation_service.create_invitation(
                self.db,
                organization_id=org.id,
                actor_membership=owner_mem,
                email="hannah.invited@example.com",
                role_id=admin_role.id,
            )
        audit_inv_create = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "invitation.created",
            )
        )
        self.assertIsNotNone(audit_inv_create)
        self.assertEqual(audit_inv_create.actor_name, "Fiona Founder")
        self.assertEqual(audit_inv_create.resource_type, "invitation")
        self.assertEqual(audit_inv_create.resource_name, "hannah.invited@example.com")
        self.assertEqual(audit_inv_create.resource_id, str(inv.id))

        # Revoke invitation
        invitation_service.revoke_invitation(
            self.db,
            organization_id=org.id,
            invitation_id=inv.id,
            current_user_id=owner.id,
        )
        audit_inv_revoke = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "invitation.revoked",
            )
        )
        self.assertIsNotNone(audit_inv_revoke)
        self.assertEqual(audit_inv_revoke.actor_name, "Fiona Founder")
        self.assertEqual(audit_inv_revoke.resource_name, "hannah.invited@example.com")

        # Create another invitation and accept it
        with patch(SEND_INVITATION_EMAIL):
            inv2 = invitation_service.create_invitation(
                self.db,
                organization_id=org.id,
                actor_membership=owner_mem,
                email="ian.invited@example.com",
                role_id=admin_role.id,
            )
        user_ian = self._create_user_with_name("Ian", "Invited", "ian.invited@example.com")
        invitation_service.accept_invitation_by_id(
            self.db,
            invitation_id=inv2.id,
            user=user_ian,
        )
        audit_inv_accept = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "invitation.accepted",
            )
        )
        self.assertIsNotNone(audit_inv_accept)
        self.assertEqual(audit_inv_accept.actor_name, "Ian Invited")
        self.assertEqual(audit_inv_accept.actor_user_id, user_ian.id)
        self.assertEqual(audit_inv_accept.resource_name, "ian.invited@example.com")

    # -------------------------------------------------------------------------
    # 5. Organization Profile, Settings, and Status Audit
    # -------------------------------------------------------------------------
    def test_organization_audit(self) -> None:
        """Verify organization profile, settings, and status update events."""
        org = self._create_organization("Audit Org Events")
        owner, owner_mem = self._create_owner_with_name(org, "Olivia", "Owner", "olivia.org@example.com")

        # 1. Profile updated
        organization_service.update_organization_profile(
            self.db,
            organization=org,
            fields_set=frozenset(["description"]),
            description="Updated Organization Profile",
            current_user_id=owner.id,
        )
        audit_prof = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "organization.profile_updated",
            )
        )
        self.assertIsNotNone(audit_prof)
        self.assertEqual(audit_prof.actor_name, "Olivia Owner")
        self.assertEqual(audit_prof.resource_type, "organization")
        self.assertEqual(audit_prof.resource_name, "Audit Org Events")
        self.assertEqual(audit_prof.resource_id, str(org.id))

        # 2. Settings updated
        organization_service.update_organization_settings(
            self.db,
            organization=org,
            updates={"allow_guest_downloads": True},
            current_user_id=owner.id,
        )
        audit_sett = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "organization.settings_updated",
            )
        )
        self.assertIsNotNone(audit_sett)
        self.assertEqual(audit_sett.actor_name, "Olivia Owner")
        self.assertEqual(audit_sett.resource_name, "Audit Org Events")

        # 3. Status changed
        organization_service.transition_organization_status(
            self.db,
            organization=org,
            membership=owner_mem,
            requested_status=OrganizationStatus.SUSPENDED,
        )
        audit_status = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "organization.status_changed",
            )
        )
        self.assertIsNotNone(audit_status)
        self.assertEqual(audit_status.actor_name, "Olivia Owner")
        self.assertEqual(audit_status.resource_name, "Audit Org Events")

    # -------------------------------------------------------------------------
    # 6. Transactional Integrity & Rollback Behavior
    # -------------------------------------------------------------------------
    def test_audit_transactional_rollback(self) -> None:
        """Verify that when a mutation rolls back, its audit event rolls back with it."""
        org = self._create_organization("Audit Rollback Org")
        owner, owner_mem = self._create_owner_with_name(org, "Rita", "Rollback", "rita.rb@example.com")

        # Create department
        department_service.create_department(
            self.db,
            organization_id=org.id,
            name="Unique Dept",
            current_user_id=owner.id,
        )

        initial_count = int(
            self.db.scalar(
                select(AuditLog).where(AuditLog.organization_id == org.id)
            ) is not None
        )

        # Attempt to create department with duplicate name (fails with DuplicateDepartmentNameError)
        with self.assertRaises(department_service.DuplicateDepartmentNameError):
            department_service.create_department(
                self.db,
                organization_id=org.id,
                name="Unique Dept",
                current_user_id=owner.id,
            )

        # Confirm no orphan audit event was persisted
        dept_created_logs = list(
            self.db.scalars(
                select(AuditLog).where(
                    AuditLog.organization_id == org.id,
                    AuditLog.action == "department.created",
                )
            ).all()
        )
        self.assertEqual(len(dept_created_logs), 1)

    # -------------------------------------------------------------------------
    # 7. Audit Log RBAC and Cross-Tenant Organization Isolation
    # -------------------------------------------------------------------------
    def test_audit_logs_rbac_and_tenant_isolation(self) -> None:
        """Verify audit_logs.view permission check and complete organization isolation."""
        org_a = self._create_organization("Org Alpha")
        owner_a, owner_mem_a = self._create_owner_with_name(org_a, "Alpha", "Lead", "alpha.lead@example.com")
        member_a, member_mem_a = self._create_member_with_name(org_a, "Alpha", "Member", "alpha.mem@example.com")

        org_b = self._create_organization("Org Beta")
        owner_b, owner_mem_b = self._create_owner_with_name(org_b, "Beta", "Lead", "beta.lead@example.com")

        # Generate some audit logs in Org A
        department_service.create_department(
            self.db,
            organization_id=org_a.id,
            name="Alpha Operations",
            current_user_id=owner_a.id,
        )

        # Member without audit_logs.view gets 403
        self._authenticate(member_a)
        res_denied = self.client.get(f"/organizations/{org_a.id}/audit-logs")
        self.assertEqual(res_denied.status_code, 403)

        # Owner A gets 200 and sees Alpha audit events
        self._authenticate(owner_a)
        res_ok = self.client.get(f"/organizations/{org_a.id}/audit-logs")
        self.assertEqual(res_ok.status_code, 200)
        data_a = res_ok.json()
        self.assertGreaterEqual(data_a["total"], 1)
        self.assertTrue(all(e["organization_id"] == str(org_a.id) for e in data_a["events"]))

        # Owner B in Org B sees 0 events for Org A (or gets 403 if querying Org A)
        self._authenticate(owner_b)
        res_cross = self.client.get(f"/organizations/{org_a.id}/audit-logs")
        self.assertEqual(res_cross.status_code, 403)

        # Owner B querying Org B sees 0 Alpha events
        res_beta = self.client.get(f"/organizations/{org_b.id}/audit-logs")
        self.assertEqual(res_beta.status_code, 200)
        data_b = res_beta.json()
        self.assertTrue(all(e["organization_id"] == str(org_b.id) for e in data_b["events"]))

    # -------------------------------------------------------------------------
    # 8. Document and Approval Audit Lifecycle
    # -------------------------------------------------------------------------
    def test_document_and_approval_audit_lifecycle(self) -> None:
        """Verify upload, metadata update, review submit, approve, archive, restore, and delete audit events."""
        org = self._create_organization("Audit Doc Org")
        admin, admin_mem = self._create_admin_with_name(org, "Alice", "Admin", "alice.doc@example.com")
        uploader, uploader_mem = self._create_owner_with_name(org, "Dan", "Doc", "dan.doc@example.com")

        coll = collection_service.create_collection(
            self.db,
            organization_id=org.id,
            name="Manuals",
            current_user_id=uploader.id,
        )

        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        # 1. Upload document
        self._authenticate(uploader)
        res_upload = self.client.post(
            f"/organizations/{org.id}/documents",
            files={"file": ("guide.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
            data={"collection_id": str(coll.id), "name": "User Guide"},
        )
        self.assertEqual(res_upload.status_code, 201)
        doc_id = res_upload.json()["document"]["id"]

        audit_upload = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.uploaded",
            )
        )
        self.assertIsNotNone(audit_upload)
        self.assertEqual(audit_upload.actor_name, "Dan Doc")
        self.assertEqual(audit_upload.actor_user_id, uploader.id)
        self.assertEqual(audit_upload.resource_type, "document")
        self.assertEqual(audit_upload.resource_name, "User Guide")
        self.assertEqual(audit_upload.outcome, "success")

        # 2. Metadata update
        self._authenticate(admin)
        res_meta = self.client.patch(
            f"/organizations/{org.id}/documents/{doc_id}",
            json={"description": "Updated user guide description"},
        )
        self.assertEqual(res_meta.status_code, 200)

        audit_meta = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.metadata_updated",
            )
        )
        self.assertIsNotNone(audit_meta)
        self.assertEqual(audit_meta.actor_name, "Alice Admin")
        self.assertEqual(audit_meta.resource_name, "User Guide")
        self.assertEqual(audit_meta.outcome, "success")

        # 3. Submit for review
        self._authenticate(uploader)
        res_sub = self.client.post(
            f"/organizations/{org.id}/documents/{doc_id}/submit",
            json={"comment": "Ready for publication"},
        )
        self.assertEqual(res_sub.status_code, 201)

        audit_sub = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.review_submitted",
            )
        )
        self.assertIsNotNone(audit_sub)
        self.assertEqual(audit_sub.actor_name, "Dan Doc")
        self.assertEqual(audit_sub.resource_name, "User Guide")
        self.assertEqual(audit_sub.outcome, "submitted")

        # 4. Review decision (approve)
        self._authenticate(admin)
        res_app = self.client.post(
            f"/organizations/{org.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved!"},
        )
        self.assertEqual(res_app.status_code, 200)

        audit_app = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.approved",
            )
        )
        self.assertIsNotNone(audit_app)
        self.assertEqual(audit_app.actor_name, "Alice Admin")
        self.assertEqual(audit_app.resource_name, "User Guide")
        self.assertEqual(audit_app.outcome, "approved")

        # 5. Archive document
        self._authenticate(admin)
        res_arc = self.client.post(f"/organizations/{org.id}/documents/{doc_id}/archive")
        self.assertEqual(res_arc.status_code, 200)

        audit_arc = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.archived",
            )
        )
        self.assertIsNotNone(audit_arc)
        self.assertEqual(audit_arc.actor_name, "Alice Admin")
        self.assertEqual(audit_arc.resource_name, "User Guide")
        self.assertEqual(audit_arc.outcome, "archived")

        # 6. Restore document
        res_res = self.client.post(f"/organizations/{org.id}/documents/{doc_id}/restore")
        self.assertEqual(res_res.status_code, 200)

        audit_res = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.restored",
            )
        )
        self.assertIsNotNone(audit_res)
        self.assertEqual(audit_res.actor_name, "Alice Admin")
        self.assertEqual(audit_res.resource_name, "User Guide")
        self.assertEqual(audit_res.outcome, "active")

        # 7. Delete document
        res_del = self.client.delete(f"/organizations/{org.id}/documents/{doc_id}")
        self.assertEqual(res_del.status_code, 200)

        audit_del = self.db.scalar(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "document.deleted",
            )
        )
        self.assertIsNotNone(audit_del)
        self.assertEqual(audit_del.actor_name, "Alice Admin")
        self.assertEqual(audit_del.resource_name, "User Guide")
        self.assertEqual(audit_del.outcome, "success")
