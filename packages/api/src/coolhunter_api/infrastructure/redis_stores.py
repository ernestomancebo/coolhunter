"""The Cache and CropStore ports on Redis. One client without decode_responses serves both."""

import asyncio
import logging
from uuid import uuid4

import redis
from redis.asyncio import Redis

from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import UpstreamError

logger = logging.getLogger(__name__)

_FAILURES = (redis.RedisError, OSError, asyncio.TimeoutError)


def _log_failure(operation: str, error: Exception) -> None:
    """Log only the exception type: never the key, the value or the message."""
    logger.warning("redis %s failed: %s", operation, type(error).__name__)


class RedisCache:
    """A best-effort string cache: any Redis failure reads as a miss or drops the write."""

    def __init__(self, client: Redis, prefix: str = "ch:cache:") -> None:
        self._client = client
        self._prefix = prefix

    async def get(self, key: str) -> str | None:
        try:
            raw = await self._client.get(self._prefix + key)
        except _FAILURES as error:
            _log_failure("get", error)
            return None
        return None if raw is None else raw.decode("utf-8")

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._client.set(
                self._prefix + key, value.encode("utf-8"), ex=ttl_seconds
            )
        except _FAILURES as error:
            _log_failure("set", error)


class RedisCropStore:
    """Holds crop bytes under unguessable refs until their TTL runs out."""

    def __init__(self, client: Redis, prefix: str = "ch:crop:") -> None:
        self._client = client
        self._prefix = prefix

    async def put(self, crop: bytes, ttl_seconds: int) -> str:
        ref = self._prefix + uuid4().hex
        try:
            await self._client.set(ref, crop, ex=ttl_seconds)
        except _FAILURES as error:
            raise to_upstream(error, UpstreamError) from None
        return ref

    async def get(self, ref: str) -> bytes | None:
        if not ref.startswith(self._prefix):
            return None
        try:
            return await self._client.get(ref)
        except _FAILURES as error:
            _log_failure("crop get", error)
            return None
