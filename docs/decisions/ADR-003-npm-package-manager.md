# ADR-003: npm is the JavaScript package manager for Stage 0/1

- **Status:** Accepted
- **Date:** 2026-12-16
- **Related PR:** review consolidation of PR-001…PR-006

## Context

The monorepo ships placeholder web apps (`apps/web-*`, `packages/ui`,
`packages/api-client`) whose CI job runs lint/typecheck/build scripts and
a dependency audit. CI previously ran the scripts with npm and `pnpm
audit` only when `pnpm-lock.yaml` files existed — an unresolved mix.

## Decision

**npm is the package manager until the web apps are real.** Concretely:

- CI runs `npm run --if-present lint|typecheck|build` for every web app
  and JS package.
- Dependency auditing runs `pnpm audit` only once lockfiles exist; until
  then the backend `pip-audit` step is the enforced audit gate, and the
  web job reports the skip explicitly rather than failing.
- When the first real web app lands, we will standardise on one manager,
  commit its lockfile(s) and make the audit step mandatory.

This is explicit rather than implicit so nobody assumes pnpm semantics
(workspaces, `pnpm -r`) are in effect.

## Consequences

- No lockfile pinning for the placeholder packages (nothing to pin yet).
- Switching to pnpm later is a deliberate, reviewed change (lockfiles,
  CI, this ADR superseded).
