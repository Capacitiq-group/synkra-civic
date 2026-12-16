"""Roles and permissions for Synkra Civic.

Roles are application data (in `role_assignment`), not Keycloak roles:
Keycloak answers "who are you", the database answers "what may you do".
The 13 roles below match the platform blueprint. Permissions are plain
string actions (``<domain>:<verb>``) checked by shared/policy.py.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    # Municipal (tenant) roles
    MUNICIPAL_ADMIN = "municipal_admin"
    EXECUTIVE = "executive"
    DEPARTMENT_HEAD = "department_head"
    SUPERVISOR = "supervisor"
    CASE_OFFICER = "case_officer"
    FIELD_INVESTIGATOR = "field_investigator"
    FIELD_SUPERVISOR = "field_supervisor"
    AUDITOR = "auditor"
    CONTACT_CENTRE = "contact_centre"
    # Synkra platform roles
    SYNKRA_SUPER_ADMIN = "synkra_super_admin"
    SYNKRA_TECH_ADMIN = "synkra_tech_admin"
    SYNKRA_SUPPORT = "synkra_support"
    SYNKRA_COMMERCIAL = "synkra_commercial"


ALL_ROLES: tuple[Role, ...] = tuple(Role)


class Action:
    """Permission constants. Every protected route checks exactly one."""

    ME_READ = "me:read"
    DEPARTMENT_READ = "department:read"
    DEPARTMENT_WRITE = "department:write"
    CONFIG_READ = "config:read"
    CONFIG_WRITE = "config:write"
    MEMBERSHIP_READ = "membership:read"
    MEMBERSHIP_WRITE = "membership:write"
    ROLE_ASSIGN = "role:assign"
    AUDIT_READ = "audit:read"
    TENANT_PROVISION = "tenant:provision"
    TENANT_READ = "tenant:read"


ALL_ACTIONS: tuple[str, ...] = (
    Action.ME_READ,
    Action.DEPARTMENT_READ,
    Action.DEPARTMENT_WRITE,
    Action.CONFIG_READ,
    Action.CONFIG_WRITE,
    Action.MEMBERSHIP_READ,
    Action.MEMBERSHIP_WRITE,
    Action.ROLE_ASSIGN,
    Action.AUDIT_READ,
    Action.TENANT_PROVISION,
    Action.TENANT_READ,
)

READ_ACTIONS = frozenset(
    {
        Action.ME_READ,
        Action.DEPARTMENT_READ,
        Action.CONFIG_READ,
        Action.MEMBERSHIP_READ,
        Action.AUDIT_READ,
        Action.TENANT_READ,
    }
)

_MUNICIPAL_BASE = frozenset({Action.ME_READ, Action.DEPARTMENT_READ})

ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    # AUDIT_READ is deliberately narrow (auditor/compliance roles only);
    # municipal admins see configuration history via config:read instead of
    # the raw audit trail. Deviation from blueprint §4.2 A is not needed —
    # this matches it.
    Role.MUNICIPAL_ADMIN: frozenset(
        {
            Action.ME_READ,
            Action.DEPARTMENT_READ,
            Action.DEPARTMENT_WRITE,
            Action.CONFIG_READ,
            Action.CONFIG_WRITE,
            Action.MEMBERSHIP_READ,
            Action.MEMBERSHIP_WRITE,
            Action.ROLE_ASSIGN,
        }
    ),
    Role.EXECUTIVE: frozenset(
        {
            Action.ME_READ,
            Action.DEPARTMENT_READ,
            Action.CONFIG_READ,
            Action.MEMBERSHIP_READ,
        }
    ),
    Role.DEPARTMENT_HEAD: _MUNICIPAL_BASE | {Action.CONFIG_READ},
    Role.SUPERVISOR: _MUNICIPAL_BASE,
    Role.CASE_OFFICER: _MUNICIPAL_BASE,
    Role.FIELD_INVESTIGATOR: _MUNICIPAL_BASE,
    Role.FIELD_SUPERVISOR: _MUNICIPAL_BASE,
    Role.AUDITOR: frozenset({Action.ME_READ, Action.AUDIT_READ}),
    Role.CONTACT_CENTRE: _MUNICIPAL_BASE,
    Role.SYNKRA_SUPER_ADMIN: frozenset(ALL_ACTIONS),
    Role.SYNKRA_TECH_ADMIN: frozenset(
        {
            Action.ME_READ,
            Action.TENANT_READ,
            Action.DEPARTMENT_READ,
            Action.CONFIG_READ,
            Action.CONFIG_WRITE,
        }
    ),
    Role.SYNKRA_SUPPORT: frozenset(
        {
            Action.ME_READ,
            Action.TENANT_READ,
            Action.MEMBERSHIP_READ,
            Action.DEPARTMENT_READ,
        }
    ),
    Role.SYNKRA_COMMERCIAL: frozenset({Action.ME_READ, Action.TENANT_READ}),
}


def permissions_for(role: str | Role) -> frozenset[str]:
    try:
        key = Role(role)
    except ValueError:
        return frozenset()
    return ROLE_PERMISSIONS.get(key, frozenset())
