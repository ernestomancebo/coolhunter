"""RedisCache and RedisCropStore on fakeredis: round trips, expiry, prefixes and failure handling."""

import asyncio
import time

import pytest
import redis
import structlog
from coolhunter_api.infrastructure.redis_stores import RedisCache, RedisCropStore
from coolhunter_api.platform.errors import UpstreamError
from fakeredis import FakeAsyncRedis


@pytest.fixture
def client():
    return FakeAsyncRedis()


@pytest.fixture
def clock(monkeypatch):
    """A movable time.time, which fakeredis reads to expire keys."""
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])

    def advance(seconds):
        now[0] += seconds

    return advance


class Broken:
    """A client whose every command fails."""

    def __init__(self, error):
        self._error = error

    async def get(self, *args, **kwargs):
        raise self._error

    async def set(self, *args, **kwargs):
        raise self._error


def run(coro):
    return asyncio.run(coro)


def test_cache_round_trip(client):
    cache = RedisCache(client)

    async def go():
        await cache.set("k", "välue ✓", 60)
        return await cache.get("k"), await cache.get("missing")

    assert run(go()) == ("välue ✓", None)


def test_cache_ttl_expires(client, clock):
    cache = RedisCache(client)

    async def go():
        await cache.set("k", "v", 10)
        before = await cache.get("k")
        clock(11)
        return before, await cache.get("k")

    assert run(go()) == ("v", None)


def test_cache_keys_are_prefixed(client):
    cache = RedisCache(client, prefix="p:")

    async def go():
        await cache.set("k", "v", 60)
        return [key async for key in client.scan_iter()]

    assert run(go()) == [b"p:k"]


@pytest.mark.parametrize(
    "error",
    [
        redis.RedisError("boom"),
        redis.ConnectionError("x"),
        OSError("x"),
        TimeoutError(),
    ],
)
def test_cache_get_on_redis_error_is_a_miss(error):
    assert run(RedisCache(Broken(error)).get("k")) is None


@pytest.mark.parametrize(
    "error",
    [
        redis.RedisError("boom"),
        redis.ConnectionError("x"),
        OSError("x"),
        TimeoutError(),
    ],
)
def test_cache_set_on_redis_error_is_dropped(error):
    assert run(RedisCache(Broken(error)).set("k", "v", 60)) is None


def test_cache_failure_logs_only_the_type():
    secret = "s3cret-key-and-value"
    cache = RedisCache(Broken(redis.RedisError(secret)))

    async def go():
        await cache.get(secret)
        await cache.set(secret, secret, 60)

    with structlog.testing.capture_logs() as logs:
        run(go())
    assert [(e["event"], e["operation"], e["error_type"]) for e in logs] == [
        ("redis_failed", "get", "RedisError"),
        ("redis_failed", "set", "RedisError"),
    ]
    assert secret not in str(logs)


def test_crop_round_trip_and_unknown_ref_is_none(client):
    store = RedisCropStore(client)

    async def go():
        ref = await store.put(b"\x00\xffcrop", 60)
        return ref, await store.get(ref), await store.get("nope")

    ref, crop, unknown = run(go())
    assert ref.startswith("ch:crop:")
    assert crop == b"\x00\xffcrop"
    assert unknown is None


def test_crop_refs_are_unique(client):
    store = RedisCropStore(client)

    async def go():
        return await store.put(b"a", 60), await store.put(b"a", 60)

    first, second = run(go())
    assert first != second


def test_crop_expires(client, clock):
    store = RedisCropStore(client)

    async def go():
        ref = await store.put(b"crop", 10)
        clock(11)
        return await store.get(ref)

    assert run(go()) is None


def test_crop_put_failure_raises_upstream_error():
    store = RedisCropStore(Broken(redis.ConnectionError("redis://user:pw@host")))
    with pytest.raises(UpstreamError) as caught:
        run(store.put(b"crop", 60))
    assert caught.value.detail == ""
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_crop_put_os_error_raises_upstream_error():
    with pytest.raises(UpstreamError):
        run(RedisCropStore(Broken(OSError("x"))).put(b"crop", 60))


def test_crop_get_on_error_is_none():
    assert run(RedisCropStore(Broken(redis.RedisError("x"))).get("ref")) is None
    assert run(RedisCropStore(Broken(OSError("x"))).get("ref")) is None


def test_crop_get_ignores_refs_outside_the_prefix(client):
    async def go():
        await client.set("other", b"secret")
        return await RedisCropStore(client).get("other")

    assert run(go()) is None
