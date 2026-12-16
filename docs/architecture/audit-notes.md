# Audit log — operational notes (record-only, from the Stage 1 review)

## Metadata PII policy

`audit_log.metadata` must contain **no resident contact details, no
anonymous-reporter identifiers, and no evidence payloads** (image bytes,
URLs of protected attachments). Allowed content: IDs of platform records
(tenant/department/user/membership/role-assignment/config ids), enum-ish
state (roles, statuses, versions), and request metadata already carried
in dedicated columns (ip, user_agent). Reviewers should reject metadata
that embeds free-text user content. A schema-lint for metadata keys is a
follow-up candidate.

## Retention and partitioning

- Retention target: **24 months hot**, then archive to object storage
  (S3 bucket `civic-audit-archive`, Glacier-class) and keep the hash chain
  anchor rows (first and last of each archived segment) in the hot table
  so cross-segment verification stays possible.
- Partitioning plan: declare `PARTITION BY RANGE (id)` (or by month on
  `created_at`) once volume justifies it — before that, the
  `(tenant_id, id DESC)` chain-head index and `(tenant_id, created_at
  DESC)` listing index are sufficient. Re-partitioning requires a planned
  migration; the append-only trigger does not block partitioning.
- Verification cost: `verify_chain()` loads a whole tenant chain in
  memory. Fine at Stage-1 volumes (per-tenant chains grow with staff
  activity, not resident traffic). If a tenant's chain approaches memory
  bounds, switch to a streaming verifier that carries only
  `(prev_hash, created_at)` between chunks — the hash fields are chosen
  so chunked recomputation is possible without changing the format.

## Offboarding procedure (why audit_log.tenant_id is ON DELETE RESTRICT)

1. Export + verify the tenant's chain (`verify_chain`), archive it.
2. Explicitly delete the tenant's audit rows in a privileged maintenance
   transaction (requires disabling the append-only trigger for that
   operation — logged and dual-approved), or retain the rows and mark the
   tenant `status='offboarded'` instead of deleting it (preferred).
3. Delete the tenant row; RESTRICT prevents accidental deletion while any
   audit rows remain.

## Platform rows and `app.actor_scope`

Platform-chain rows (`tenant_id IS NULL`) are writable only inside a
transaction that sets `app.actor_scope = 'platform'` (RLS-enforced).
Only the platform connection used by provisioning/ops holds that
authority; the tenant app role can never set it, and tenant sessions can
neither read nor write platform rows.
