"""A round trip against a real Redis; skipped unless COOLHUNTER_TEST_REDIS_URL is set."""

import asyncio
import os

import pytest
from coolhunter_api.infrastructure.redis_stores import RedisCache, RedisCropStore
from redis.asyncio import Redis

pytestmark = pytest.mark.integration


def test_live_round_trip():
    url = os.environ.get("COOLHUNTER_TEST_REDIS_URL")
    if not url:
        pytest.skip("set COOLHUNTER_TEST_REDIS_URL to run against a real Redis")

    async def go():
        client = Redis.from_url(url)
        try:
            cache = RedisCache(client, prefix="ch:test:cache:")
            crops = RedisCropStore(client, prefix="ch:test:crop:")
            await cache.set("k", "välue", 30)
            ref = await crops.put(b"\x00\xffcrop", 30)
            return await cache.get("k"), await crops.get(ref), await crops.get("nope")
        finally:
            await client.aclose()

    assert asyncio.run(go()) == ("välue", b"\x00\xffcrop", None)
