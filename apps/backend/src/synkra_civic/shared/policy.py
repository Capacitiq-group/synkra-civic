"""Authorization policy: role assignments -> allow/deny per action.

`authorize(principal, action, resource)` is the single gate every
protected route calls. It evaluates the principal's role assignments
loaded from the database by shared/security.py:

- an assignment grants an action when its role permits the action,
- the assignment is active (not expired) and its `read_only` flag permits
  it (read-only assignments may only perform read actions),
- the assignment's scope matches the resource (scope_type ``tenant``
  grants everything inside the tenant; ``department``/``ward``/``case``
  grant only actions on that exact resource).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from synkra_civic.shared.rbac import READ_ACTIONS, Action, permissions_for


class PrincipalLike(Protocol):
    """Documentation of the principal shape authorize() relies on
    (the concrete class is security.Principal; typed as Any at call sites
    because ORM model attributes don't structurally match Protocols)."""

    tenant_id: uuid.UUID | None
    role_assignments: Sequence[RoleAssignmentLike]


class RoleAssignmentLike(Protocol):
    """Shape of an active role assignment (see identity.models.RoleAssignment)."""

    tenant_id: uuid.UUID
    role: str
    scope_type: str
    scope_id: uuid.UUID | None
    read_only: bool
    expires_at: dt.datetime | None


class ForbiddenError(PermissionError):
    """The principal is authenticated but not allowed to do this."""


@dataclass(frozen=True)
class Resource:
    type: str  # "tenant" | "department" | "ward" | "case" | ...
    id: uuid.UUID | None = None


def _scope_matches(assignment: RoleAssignmentLike, resource: Resource | None) -> bool:
    if assignment.scope_type == "tenant":
        return True
    if resource is None:
        return False  # tenant-wide action requested; scoped assignments don't grant it
    if resource.type != assignment.scope_type:
        return False
    return assignment.scope_id == resource.id


def authorize(
    principal: Any,
    action: str,
    resource: Resource | None = None,
) -> bool:
    """True when the principal may perform `action` on `resource`.

    Raises ForbiddenError when not (that is the error routes propagate).
    The tenant the action takes place in is `principal.tenant_id` (set by
    the tenant-context resolution before authorize runs).
    """
    if action == Action.ME_READ:
        # Own resource: every authenticated principal may read itself.
        return True

    tenant_id = principal.tenant_id
    if tenant_id is None:
        raise ForbiddenError("No tenant selected for this action")

    now = dt.datetime.now(dt.UTC)
    for assignment in principal.role_assignments:
        if assignment.tenant_id != tenant_id:
            continue
        if assignment.expires_at is not None and assignment.expires_at <= now:
            continue
        if assignment.read_only and action not in READ_ACTIONS:
            continue
        if action not in permissions_for(assignment.role):
            continue
        if _scope_matches(assignment, resource):
            return True

    raise ForbiddenError(f"Not allowed: {action}")


def permitted(
    principal: Any, action: str, resource: Resource | None = None
) -> bool:
    """Non-raising variant for tests and conditional UI logic."""
    try:
        return authorize(principal, action, resource)
    except ForbiddenError:
        return False
