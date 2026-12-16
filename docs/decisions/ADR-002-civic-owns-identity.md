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

## Amendment (2026-12-16, review consolidation): token claim shape and registration separation

**Audience claim.** Keycloak does not include the client ID in the `aud`
claim by default. Each client in `infra/keycloak/realm-synkra-civic.json`
now carries an *audience* protocol mapper (`oidc-audience-mapper`) that
adds its own client ID to the access token's `aud`. The backend accepts a
token when `aud` contains ANY of the configured clients
(`KEYCLOAK_AUDIENCES=civic-resident,civic-staff,civic-admin`) and `azp` is
one of them. Expected claim shape:

```json
{"iss": ".../realms/synkra-civic", "aud": ["civic-staff"], "azp": "civic-staff", "sub": "..."}
```

**Registration separation (blueprint §15.1 deviation).** A separate
resident realm was considered and deferred: it doubles realm operations
for Stage 1. Instead, the single realm keeps `registrationAllowed: true`
for residents, and `civic-staff` / `civic-admin` are bound to a dedicated
`browser-staff` authentication flow that contains no self-registration
path; staff accounts are provisioned by municipalities or federated at
onboarding. **Known limitation:** Keycloak's "Register" link is a
realm-level setting, so the link remains visible on staff login pages;
users who self-register land in the resident population and gain nothing
without a tenant membership/role (every staff action requires a DB-backed
role assignment). This is a documented deviation from §15.1, to be closed
by splitting the realm when staff onboarding volume justifies it.
