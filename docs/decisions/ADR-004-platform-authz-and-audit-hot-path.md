# ADR-004: Platform authorization interim and audit hot-path decisions

- **Status:** Accepted
- **Date:** 2026-12-16
- **Related PR:** review consolidation of PR-001…PR-006

## Decision 1 — Platform authorization is realm-role-based (interim)

The architecture states that the database answers authorization. For
**platform staff** (`synkra_super_admin`) this is not yet true: the
`role_assignment` table is tenant-scoped (`tenant_id NOT NULL`), so a
platform actor who belongs to no tenant cannot hold a DB row. The
provisioning endpoint therefore checks the `synkra_super_admin` realm
role in the token (`realm_access.roles`).

**Accepted risk:** anyone who can assign Keycloak realm roles can create
tenants. Mitigations in force until the DB-backed replacement:

- `synkra_super_admin` is held by named platform staff only; assignment is
  an auditable Keycloak operation (admin events) performed by platform ops.
- MFA is required for privileged roles (OTP-bound admin flow).
- Provisioning itself is audited (`tenant.provisioned` platform-chain
  event with the acting user id).
- **Plan (Stage 2):** a platform-scoped `platform_role_assignment` table
  (no tenant FK), seeded at onboarding, checked by the policy module; realm
  roles degrade to authentication-only. Tracked in the Stage 2 backlog.

`admin_keycloak_subject` at provisioning may reference a subject that has
not logged in yet — the local `user` row is created immediately and links
on first login via the immutable `keycloak_subject` join. Intentional.

## Decision 2 — Login events are security logs, not audit rows

Unauthenticated login failures were briefly written to `audit_log` as
platform-chain rows. Removed, because (a) the RLS model now forbids
tenant sessions from writing platform rows (`app.actor_scope` gate), so
the app role cannot record them, and (b) a global platform-chain advisory
lock reachable by unauthenticated traffic is a cheap DoS. Login success
was removed from the audit log for the same lock-contention reason (one
platform-chain write per authenticated request).

Both events are now **structured security log records**
(`auth.login_failure`, `auth.login_success` with reason/ip/user-agent /
correlation id) — queryable, rate-limited by the log pipeline, and
outside the tamper-evident chain. The audit log keeps **state-changing
and platform events**: provisioning, config.created, membership.created,
role_assignment.created, user provisioning, membership/role changes, and
`audit.read`.

Deviation from the Stage-1 plan ("login success/failure recorded in
audit_log") is accepted; if compliance later requires authentication
events in the chain, they go through the platform role with a dedicated
lock key and bounded buffering.

## Decision 3 — Tenant slug enumeration returns 404

Unknown slug and known-but-not-a-member both return **404** so callers
cannot enumerate tenant slugs. Members still select their own tenant
normally; the response difference is documented here.
