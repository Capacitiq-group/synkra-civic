"""Audit service: append-only, hash-chained audit records.

`record()` writes INSIDE the caller's transaction, so the audit entry
commits or rolls back together with the change it describes. The hash
chain is per tenant (and one chain for platform events, tenant_id NULL):

    hash = sha256(prev_hash | tenant_key | actor_type | actor_id | action |
                  resource_type | resource_id | metadata_json | created_at)

`created_at` is normalised to UTC before hashing so verification is stable
regardless of the database session's TimeZone setting. A per-tenant
advisory transaction lock serialises concurrent writers so `prev_hash` is
always the current chain head; platform writes additionally require the
`app.actor_scope = 'platform'` transaction context (enforced by RLS).
`verify_chain()` recomputes the whole chain in memory (bounded by tenant —
see docs/architecture/audit-notes.md for the partitioning note) and
reports the first inconsistent row.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

PLATFORM_TENANT_KEY = "platform"
GENESIS_HASH = "0" * 64


def _canonical_metadata(metadata: dict | None) -> str:
    return json.dumps(metadata or {}, sort_keys=True, separators=(",", ":"), default=str)


def _compute_hash(
    *,
    prev_hash: str,
    tenant_key: str,
    actor_type: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str | None,
    metadata: dict | None,
    created_at: dt.datetime,
) -> str:
    payload = "|".join(
        [
            prev_hash,
            tenant_key,
            actor_type,
            actor_id,
            action,
            resource_type,
            resource_id or "",
            _canonical_metadata(metadata),
            created_at.astimezone(dt.UTC).isoformat(),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def _lock_chain(session: AsyncSession, tenant_key: str) -> None:
    # hashtext gives a stable per-tenant bigint for the advisory lock.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"audit-chain:{tenant_key}"},
    )


async def record(
    session: AsyncSession,
    *,
    actor_type: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    tenant_id: uuid.UUID | None = None,
    metadata: dict | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Append one audit entry inside the caller's transaction.

    Raw SQL INSERT (the ORM path is not used here so the statement is
    exactly what the RLS policy evaluates). The caller owns the commit;
    on rollback the entry disappears together with the change it
    describes. Returns None (the chain content does not include the row
    id; read it back from the table if needed).
    """
    tenant_key = str(tenant_id) if tenant_id else PLATFORM_TENANT_KEY
    await _lock_chain(session, tenant_key)
    if tenant_id is None:
        # Platform-row gate (RLS): requires a non-app connection AND this
        # transaction-local scope marker.
        await session.execute(text("SELECT set_config('app.actor_scope', 'platform', true)"))

    head = (
        await session.execute(
            text(
                "SELECT hash FROM audit_log "
                "WHERE tenant_id IS NOT DISTINCT FROM :tenant_id "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"tenant_id": tenant_id},
        )
    ).scalar_one_or_none()
    prev_hash = head or GENESIS_HASH

    created_at = dt.datetime.now(dt.UTC)
    entry_hash = _compute_hash(
        prev_hash=prev_hash,
        tenant_key=tenant_key,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata,
        created_at=created_at,
    )

    await session.execute(
            text(
                "INSERT INTO audit_log (tenant_id, actor_type, actor_id, action, "
                "resource_type, resource_id, metadata, ip, user_agent, created_at, "
                "prev_hash, hash) "
                "VALUES (:tenant_id, :actor_type, :actor_id, :action, :resource_type, "
                ":resource_id, CAST(:metadata AS jsonb), CAST(:ip AS inet), :user_agent, "
                ":created_at, :prev_hash, :hash)"
            ),
            {
                "tenant_id": tenant_id,
                "actor_type": actor_type,
                "actor_id": actor_id,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "metadata": _canonical_metadata(metadata),
                "ip": ip,
                "user_agent": user_agent,
                "created_at": created_at,
                "prev_hash": prev_hash,
                "hash": entry_hash,
            },
        )
    return None


async def verify_chain(
    session: AsyncSession, tenant_id: uuid.UUID | None
) -> tuple[bool, int | None]:
    """Recompute the chain for one tenant (None = platform chain).

    Returns (ok, first_bad_id): ok is False when any stored hash differs
    from the recomputed value or the linkage is broken.
    """
    tenant_key = str(tenant_id) if tenant_id else PLATFORM_TENANT_KEY
    result = await session.execute(
        text(
            "SELECT id, tenant_id, actor_type, actor_id, action, resource_type, "
            "resource_id, metadata, created_at, prev_hash, hash "
            "FROM audit_log WHERE tenant_id IS NOT DISTINCT FROM :tenant_id "
            "ORDER BY id ASC"
        ),
        {"tenant_id": tenant_id},
    )
    rows = result.mappings().all()

    expected_prev = GENESIS_HASH
    for row in rows:
        created_at: dt.datetime = row["created_at"]
        # Normalise to UTC (asyncpg may surface the session TimeZone):
        # the hash must be independent of the reading session.
        created_at = created_at.astimezone(dt.UTC)
        recomputed = _compute_hash(
            prev_hash=expected_prev,
            tenant_key=tenant_key,
            actor_type=row["actor_type"],
            actor_id=row["actor_id"],
            action=row["action"],
            resource_type=row["resource_type"],
            resource_id=row["resource_id"],
            metadata=row["metadata"],
            created_at=created_at,
        )
        if row["prev_hash"] != expected_prev or row["hash"] != recomputed:
            return False, row["id"]
        expected_prev = row["hash"]

    return True, None
