# ADR-002: Civic owns identity — Keycloak, no PocketBase / Synkra OS dependency

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Synkra engineering
- **Related PR:** PR-004 (`feat/004-identity`)

## Context

The previous Synkra architecture (documented in `synkra-os`'s
`SYNKRA-ARCHITECTURE.md`) delegated identity and persistence to PocketBase
instances, with each product owning a PocketBase app. This repository's old
README pointed at that document as canonical.

Synkra Civic is a **multi-tenant platform operated by Synkra on behalf of
municipalities**. It must satisfy requirements PocketBase's auth cannot:
per-tenant identity federation (staff accounts sourced from a municipality's
existing OIDC/SAML provider), MFA for privileged roles, centrally-auditable
authentication events, and token-based access for three distinct client
types (resident, staff, admin) plus Synkra's own platform staff.

## Decision

1. **The Civic platform owns its identity store.** No dependency on
   PocketBase or any `synkra-os` component.
2. **Keycloak is the identity provider.** One realm (`synkra-civic`), three
   clients: `civic-resident`, `civic-staff`, `civic-admin`. The realm is
   version-controlled (`infra/keycloak/`) so environments are reproducible.
3. **Residents** self-register through Keycloak (realm-managed accounts).
   The backend provisions the local `user` row idempotently on first
   authenticated call.
4. **Staff federation** (municipality-owned OIDC/SAML identity providers) is
   configured per tenant at onboarding in Keycloak — never hard-coded. This
   configuration is an onboarding-time step, not application code.
5. **MFA is required** for `civic-admin` and privileged staff roles
   (Keycloak OTP policy / required actions).
6. The backend validates Keycloak-issued JWTs against the realm's JWKS and
   treats the Keycloak `sub` as the immutable external identity; application
   data (memberships, roles, scopes) stays in Civic's own database, where it
   is tenant-isolated and auditable.

## Consequences

- Local development and CI need a Keycloak instance (provided in
  `infra/compose`); tests that need tokens sign their own JWTs with a
  locally-generated key and inject the matching JWKS.
- Identity events (login success/failure, provisioning, role changes) flow
  into Civic's audit log from PR-005.
- Removing PocketBase from the estate is a migration for the *utilities*
  product only, which is retired anyway (ADR-001).
