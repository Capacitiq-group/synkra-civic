"""Role matrix, read-only, expiry and scope tests for the policy module.

The matrix test iterates every role against every action and compares the
outcome with ROLE_PERMISSIONS — a single table drives expectations.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from synkra_civic.shared.policy import (
    ForbiddenError,
    Resource,
    authorize,
    permitted,
)
from synkra_civic.shared.rbac import ALL_ACTIONS, ALL_ROLES, Action, Role, permissions_for


class FakeAssignment:
    def __init__(
        self,
        role: str,
        *,
        tenant_id: uuid.UUID | None = None,
        scope_type: str = "tenant",
        scope_id: uuid.UUID | None = None,
        read_only: bool = False,
        expires_at: dt.datetime | None = None,
    ) -> None:
        self.tenant_id = tenant_id or uuid.uuid4()
        self.role = role
        self.scope_type = scope_type
        self.scope_id = scope_id
        self.read_only = read_only
        self.expires_at = expires_at


class FakePrincipal:
    def __init__(self, assignments: list[FakeAssignment], tenant_id: uuid.UUID | None = None):
        self.user = None
        self.claims = {}
        self.memberships = []
        self.role_assignments = assignments
        if tenant_id is not None:
            self.tenant_id = tenant_id
        elif assignments:
            self.tenant_id = assignments[0].tenant_id
        else:
            self.tenant_id = None


TENANT = uuid.uuid4()
OTHER_TENANT = uuid.uuid4()


class TestRoleMatrix:
    @pytest.mark.parametrize("role", ALL_ROLES)
    def test_role_matrix(self, role: Role) -> None:
        """Every role, against every action — expected allow/deny comes from
        the single ROLE_PERMISSIONS table."""
        principal = FakePrincipal([FakeAssignment(role, tenant_id=TENANT)], tenant_id=TENANT)
        granted = permissions_for(role)
        for action in ALL_ACTIONS:
            if action in granted:
                assert authorize(principal, action) is True, f"{role} should allow {action}"
            else:
                with pytest.raises(ForbiddenError):
                    authorize(principal, action)

    def test_other_tenants_assignments_do_not_apply(self) -> None:
        # municipal_admin of another tenant must not grant actions here
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=OTHER_TENANT)],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ) is False

    def test_no_tenant_selected_rejects_tenant_actions(self) -> None:
        principal = FakePrincipal([FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT)])
        principal.tenant_id = None  # simulate "no tenant resolved yet"
        assert principal.tenant_id is None
        with pytest.raises(ForbiddenError):
            authorize(principal, Action.DEPARTMENT_READ)


class TestReadOnlyAssignments:
    def test_read_only_assignment_allows_reads(self) -> None:
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT, read_only=True)],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ) is True
        # AUDIT_READ is narrowed to auditor/compliance roles (review B4.18).
        assert permitted(principal, Action.AUDIT_READ) is False

    def test_read_only_assignment_blocks_writes(self) -> None:
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT, read_only=True)],
            tenant_id=TENANT,
        )
        write_actions = (
            Action.DEPARTMENT_WRITE,
            Action.CONFIG_WRITE,
            Action.MEMBERSHIP_WRITE,
            Action.ROLE_ASSIGN,
            Action.TENANT_PROVISION,
        )
        for write_action in write_actions:
            with pytest.raises(ForbiddenError):
                authorize(principal, write_action)


class TestExpiredAssignments:
    def test_expired_assignment_denies(self) -> None:
        expired = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT, expires_at=expired)],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ) is False

    def test_future_expiry_allows(self) -> None:
        future = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT, expires_at=future)],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ) is True


class TestScopes:
    def test_department_head_scoped_to_their_department(self) -> None:
        dep_a = uuid.uuid4()
        dep_b = uuid.uuid4()
        principal = FakePrincipal(
            [
                FakeAssignment(
                    Role.DEPARTMENT_HEAD,
                    tenant_id=TENANT,
                    scope_type="department",
                    scope_id=dep_a,
                )
            ],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ, Resource("department", dep_a))
        with pytest.raises(ForbiddenError):
            authorize(principal, Action.DEPARTMENT_READ, Resource("department", dep_b))
        # tenant-wide actions are not granted by department-scoped assignments
        assert permitted(principal, Action.CONFIG_READ) is False

    def test_ward_scope(self) -> None:
        ward = uuid.uuid4()
        principal = FakePrincipal(
            [
                FakeAssignment(
                    Role.SUPERVISOR, tenant_id=TENANT, scope_type="ward", scope_id=ward
                )
            ],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ, Resource("ward", ward))
        assert permitted(principal, Action.DEPARTMENT_READ, Resource("department")) is False

    def test_tenant_scope_grants_everything_in_tenant(self) -> None:
        principal = FakePrincipal(
            [FakeAssignment(Role.MUNICIPAL_ADMIN, tenant_id=TENANT, scope_type="tenant")],
            tenant_id=TENANT,
        )
        assert permitted(principal, Action.DEPARTMENT_READ, Resource("department", uuid.uuid4()))
        assert permitted(principal, Action.CONFIG_WRITE, Resource("tenant", TENANT))
