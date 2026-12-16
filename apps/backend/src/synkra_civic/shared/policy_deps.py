"""Authorization dependency: one checked action per protected route."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException

from synkra_civic.shared.policy import ForbiddenError, Resource, authorize
from synkra_civic.shared.security import Principal, get_principal


def require_action(
    action: str, resource_type: str | None = None
) -> Callable[..., Any]:
    """Build a dependency that authorizes `action` for the request.

    Use it directly for actions that need no tenant resource, or combine
    with tenant-context resolution (modules/tenancy/context.py) which
    authorizes against the resolved tenant.
    """

    async def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        resource = Resource(resource_type) if resource_type else None
        try:
            authorize(principal, action, resource)
        except ForbiddenError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return principal

    dependency.__synkra_auth__ = True  # type: ignore[attr-defined]
    return dependency
