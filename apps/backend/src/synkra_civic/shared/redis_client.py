"""Redis client factory.

Centralised so tests can substitute fakeredis without touching callers.
"""

from __future__ import annotations

import redis.asyncio as aioredis

from synkra_civic.shared.config import Settings


def create_redis(settings: Settings) -> aioredis.Redis:
    return aioredis.from_url(settings.redis_url, decode_responses=True)
