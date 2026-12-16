<!--
Every PR needs review and approval before merge — including from admins.
Delete sections that do not apply; keep the checklist complete.
-->

## What

<!-- One paragraph: what this PR does and why. Link the ADR if decisions were made. -->

## PR scope (from the implementation brief)

<!-- e.g. PR-003 — Stage 1a: tenancy and RLS -->

## How it was tested

- [ ] `pytest` runs locally and in CI (paste the summary line: `N passed`)
- [ ] New behaviour has tests; failing behaviour has a failing-then-passing test
- [ ] `ruff check` clean
- [ ] `mypy` clean (backend)

## Reviewer checklist (blocking — do not approve with these unchecked)

- [ ] **Original code only** — nothing copied, pasted, vendored or adapted
      from FixMyStreet, Ushahidi or any other repository; public
      docs/specs used as references only
- [ ] **No AGPL dependencies** — allowed licences: MIT, BSD, Apache-2.0,
      PostgreSQL Licence, ISC (verify any *new* dependency's licence)
- [ ] **No secrets** — `.env.example` updated for any new env var; no
      credentials in code, tests, fixtures or commit history
- [ ] **Feature branch** (`feat/...`), no direct commits to `main`
- [ ] If files were deleted: the classification (keep/move/delete) is in the
      PR description **above** the deletion
- [ ] Docs updated where behaviour/architecture changed (ADR if a decision)

## Deviations from the brief

<!-- List any, with the reason. "None" is a valid answer. -->
