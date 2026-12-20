"""Exercise the 10ML adapter against synthetic HTTP responses."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.infrastructure import tenml_catalog
from coolhunter_api.infrastructure.tenml_catalog import TenMLCatalog
from coolhunter_api.platform.errors import FragranceCatalogUnavailable

URL = "https://catalog.test/api/v1"


def perfume(**changes) -> dict:
    return {
        "id": "test-perfume",
        "house": "Test House",
        "name": "Test Perfume",
        "concentration": "EDP",
        "family": "Woody",
        "accords": ["woody", "citrus"],
        "key_notes": ["cedar"],
        "pyramid": {"top": ["lemon"], "heart": ["cedar"], "base": []},
        "occasions": ["evening"],
        "projection": 4,
        "longevity": 5,
        "character": "Woody and aromatic",
        "links": [{"type": "try", "url": "https://10ml.com/search?q=Test"}],
        **changes,
    }


def result(*items, **changes):
    return httpx.Response(200, json={"results": list(items), **changes})


class Wire:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class Time:
    def __init__(self):
        self.value = 100.0
        self.waits: list[float] = []

    def now(self):
        return self.value

    async def pause(self, seconds):
        self.waits.append(seconds)
        self.value += seconds
        await asyncio.sleep(0)


@pytest.fixture
def clock(monkeypatch):
    clock = Time()
    monkeypatch.setattr(tenml_catalog, "_now", clock.now)
    monkeypatch.setattr(tenml_catalog, "_pause", clock.pause)
    return clock


def run(wire, operation):
    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
            return await operation(TenMLCatalog(client, URL))

    return asyncio.run(call())


def test_search_decodes_detailed_profile_and_escapes_query():
    wire = Wire(result(perfume()))
    profiles = run(wire, lambda catalog: catalog.search("Citrus & Cedar", limit=20))
    (profile,) = profiles
    assert profile.id == "test-perfume"
    assert profile.house == "Test House"
    assert profile.concentration == "Eau de parfum"
    assert profile.accords == ("woody", "citrus")
    assert profile.pyramid.top == ("lemon",)
    assert profile.pyramid.base == ()
    assert profile.projection == 4
    assert profile.source_url == "https://10ml.com/search?q=Test"
    assert wire.requests[0].url.path == "/api/v1/perfumes"
    assert dict(wire.requests[0].url.params) == {
        "q": "Citrus & Cedar",
        "limit": "20",
        "format": "detailed",
    }


def test_relaxed_search_returns_evidence_for_application_rating():
    wire = Wire(result(perfume(accords=["woody"]), relaxed=True))
    profiles = run(wire, lambda catalog: catalog.search(accord="citrus"))
    assert profiles[0].accords == ("woody",)
    assert wire.requests[0].url.params["accords"] == "citrus"


def test_lookup_accepts_only_exact_id():
    wire = Wire(
        httpx.Response(200, json={"found": True, "exact": True, "perfume": perfume()})
    )
    profile = run(wire, lambda catalog: catalog.lookup("test-perfume"))
    assert profile.id == "test-perfume"
    assert wire.requests[0].url.path == "/api/v1/perfumes/test-perfume"


@pytest.mark.parametrize(
    "body,status",
    [
        ({"found": False, "exact": False}, 404),
        ({"found": True, "exact": False, "perfume": perfume(id="other")}, 200),
        ({"found": True, "exact": True, "perfume": perfume(id="other")}, 200),
        ({"found": False, "exact": False}, 200),
    ],
)
def test_missing_and_ambiguous_lookup_do_not_resolve(body, status):
    wire = Wire(httpx.Response(status, json=body))
    assert run(wire, lambda catalog: catalog.lookup("test-perfume")) is None
    assert len(wire.requests) == 1


def test_similarity_uses_name_and_house_then_checks_target_identity():
    wire = Wire(
        httpx.Response(
            200,
            json={
                "target": {"id": "test-perfume"},
                "results": [{"perfume": perfume(id="other")}],
            },
        )
    )
    source = FragranceProfile(id="test-perfume", house="Test & House", name="A Name")
    assert run(wire, lambda catalog: catalog.similar(source))[0].id == "other"
    assert dict(wire.requests[0].url.params) == {
        "perfume": "A Name",
        "house": "Test & House",
        "limit": "10",
        "format": "detailed",
    }
    mismatch = Wire(
        httpx.Response(
            200, json={"target": {"id": "other"}, "results": [{"perfume": perfume()}]}
        )
    )
    assert run(mismatch, lambda catalog: catalog.similar(source)) == ()


def test_unknown_evidence_stays_unknown_and_unsafe_link_is_ignored():
    wire = Wire(
        result(
            {
                "id": "example",
                "house": "House",
                "name": "Name",
                "links": [{"type": "try", "url": "https://10ml.com.evil.test/"}],
            }
        )
    )
    (profile,) = run(wire, lambda catalog: catalog.search())
    assert profile.projection is None
    assert profile.longevity is None
    assert profile.pyramid is None
    assert profile.accords is None
    assert profile.concentration is None
    assert profile.source_url == "https://10ml.com/perfume-api"


def test_malformed_success_does_not_retry():
    wire = Wire(httpx.Response(200, text="oops"))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda catalog: catalog.search())
    assert len(wire.requests) == 1


def test_retries_transient_transport_error_then_succeeds(clock):
    wire = Wire(httpx.ConnectError("private URL"), result(perfume()))
    assert run(wire, lambda catalog: catalog.search())[0].id == "test-perfume"
    assert len(wire.requests) == 2
    assert 0.5 <= clock.waits[0] <= 2


def test_retries_503_then_succeeds(clock):
    wire = Wire(httpx.Response(503), result(perfume()))
    assert run(wire, lambda catalog: catalog.search())
    assert len(wire.requests) == 2


@pytest.mark.parametrize("header", ["2", "http-date"])
def test_retry_after_seconds_and_http_date_are_respected(clock, header):
    # Built now, not at collection, so a long run cannot age it.
    if header == "http-date":
        header = format_datetime(datetime.now(UTC) + timedelta(seconds=4), usegmt=True)
    wire = Wire(httpx.Response(429, headers={"Retry-After": header}), result())
    assert run(wire, lambda catalog: catalog.search()) == ()
    assert len(wire.requests) == 2
    assert sum(clock.waits) >= 2


def test_long_retry_after_returns_unavailable_without_retry(clock):
    wire = Wire(httpx.Response(429, headers={"Retry-After": "20"}))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda catalog: catalog.search())
    assert len(wire.requests) == 1
    assert clock.waits == []


def test_retry_exhaustion_only_two_attempts(clock):
    wire = Wire(httpx.Response(502), httpx.Response(502))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda catalog: catalog.search())
    assert len(wire.requests) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404, 501])
def test_permanent_error_does_not_retry(clock, status):
    wire = Wire(httpx.Response(status))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda catalog: catalog.search())
    assert len(wire.requests) == 1
    assert clock.waits == []


def test_timeout_and_cancellation_bound_retry_and_backoff(monkeypatch):
    monkeypatch.setattr(tenml_catalog, "_ATTEMPT_TIMEOUT", 0.01)
    entered = asyncio.Event()
    attempts = 0

    async def handler(request):
        nonlocal attempts
        attempts += 1
        entered.set()
        await asyncio.sleep(10)

    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            task = asyncio.create_task(TenMLCatalog(client, URL).search())
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0.02)

    asyncio.run(call())
    assert attempts == 1


def test_retry_after_blocks_queued_requests(clock):
    async def call():
        requests = []

        async def handler(request):
            requests.append(clock.now())
            if len(requests) == 1:
                return httpx.Response(503, headers={"Retry-After": "3"})
            return result()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            catalog = TenMLCatalog(client, URL)
            await asyncio.gather(catalog.search("one"), catalog.search("two"))
        assert len(requests) == 3
        assert all(t >= requests[0] + 3 for t in requests[1:])

    asyncio.run(call())


def test_cache_reuses_success_until_expiry(clock):
    wire = Wire(
        httpx.Response(
            200, json={"results": [perfume()]}, headers={"Cache-Control": "max-age=10"}
        ),
        result(perfume(id="new")),
    )

    async def call(catalog):
        assert (await catalog.search(" cedar "))[0].id == "test-perfume"
        clock.value += 9
        assert (await catalog.search("cedar"))[0].id == "test-perfume"
        clock.value += 2
        assert (await catalog.search("cedar"))[0].id == "new"

    run(wire, call)
    assert len(wire.requests) == 2


def test_cache_respects_no_store(clock):
    wire = Wire(
        httpx.Response(
            200, json={"results": []}, headers={"Cache-Control": "no-store"}
        ),
        result(),
    )

    async def call(catalog):
        await catalog.search()
        await catalog.search()

    run(wire, call)
    assert len(wire.requests) == 2


def test_identical_in_flight_calls_share_request():
    async def call():
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0)
            return result()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            catalog = TenMLCatalog(client, URL)
            assert await asyncio.gather(catalog.search("a"), catalog.search("a")) == [
                (),
                (),
            ]
        assert calls == 1

    asyncio.run(call())


def test_failure_is_not_cached():
    wire = Wire(httpx.Response(401), result())

    async def call(catalog):
        with pytest.raises(FragranceCatalogUnavailable):
            await catalog.search()
        assert await catalog.search() == ()

    run(wire, call)
    assert len(wire.requests) == 2


def test_documented_uncovered_invalid_request_is_an_empty_lookup():
    wire = Wire(
        httpx.Response(
            400,
            json={
                "error": {
                    "code": "invalid_request",
                    "message": "That is not covered by the 10ML Fragrance Index.",
                },
                "total": 0,
            },
        )
    )
    assert run(wire, lambda catalog: catalog.lookup("not-covered")) is None
    assert len(wire.requests) == 1


def test_attempt_timeout_retries_once(clock, monkeypatch):
    monkeypatch.setattr(tenml_catalog, "_ATTEMPT_TIMEOUT", 0.01)

    async def call():
        attempts = 0

        async def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                await asyncio.sleep(10)
            return result()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await TenMLCatalog(client, URL).search() == ()
        assert attempts == 2

    asyncio.run(call())


def test_provider_cooldown_extends_to_new_logical_calls(clock):
    wire = Wire(httpx.Response(429, headers={"Retry-After": "20"}))

    async def call(catalog):
        with pytest.raises(FragranceCatalogUnavailable):
            await catalog.search("one")
        with pytest.raises(FragranceCatalogUnavailable):
            await catalog.search("two")

    run(wire, call)
    assert len(wire.requests) == 1


def test_upstream_concurrency_never_exceeds_three():
    async def call():
        active = 0
        maximum = 0

        async def handler(request):
            nonlocal active, maximum
            active += 1
            maximum = max(active, maximum)
            await asyncio.sleep(0)
            active -= 1
            return result()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            catalog = TenMLCatalog(client, URL)
            await asyncio.gather(*(catalog.search(str(i)) for i in range(8)))
        assert maximum == 3

    asyncio.run(call())


def test_cancelled_coalesced_waiter_does_not_cancel_other_waiter():
    async def call():
        responding = asyncio.Event()
        entered = asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            entered.set()
            await responding.wait()
            return result()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            catalog = TenMLCatalog(client, URL)
            first = asyncio.create_task(catalog.search("same"))
            await entered.wait()
            second = asyncio.create_task(catalog.search("same"))
            await asyncio.sleep(0)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            responding.set()
            assert await second == ()
        assert calls == 1

    asyncio.run(call())


@pytest.mark.parametrize("body", [b"", b"<html>Not Found</html>", b"not json"])
def test_lookup_404_with_non_json_body_is_a_miss(body):
    wire = Wire(httpx.Response(404, content=body))
    assert run(wire, lambda catalog: catalog.lookup("test-perfume")) is None
    assert len(wire.requests) == 1


def test_search_404_is_still_unavailable():
    wire = Wire(httpx.Response(404, content=b"<html>Not Found</html>"))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda catalog: catalog.search())


def test_long_retry_after_cooldown_is_honored(clock):
    far = format_datetime(datetime.now(UTC) + timedelta(days=2), usegmt=True)
    assert tenml_catalog._retry_after("86400") == 86400.0
    assert 172798 < tenml_catalog._retry_after(far) <= 172800
    assert tenml_catalog._retry_after("20") == 20.0

    wire = Wire(httpx.Response(429, headers={"Retry-After": "86400"}))
    seen = []

    async def call(catalog):
        with pytest.raises(FragranceCatalogUnavailable):
            await catalog.search("one")
        seen.append(catalog._cooldown_until - clock.now())

    run(wire, call)
    assert seen == [86400.0]


def test_lookup_uses_selected_name_and_verifies_id_when_provider_path_is_unreliable():
    wire = Wire(
        result(
            perfume(id="different-variant", concentration="EDT"),
            perfume(id="test-perfume", concentration="EDP"),
        )
    )
    profile = run(
        wire,
        lambda catalog: catalog.lookup(
            "test-perfume", label="Test House · Test Perfume · Eau de parfum"
        ),
    )
    assert profile is not None
    assert profile.id == "test-perfume"
    assert profile.concentration == "Eau de parfum"
    assert wire.requests[0].url.path == "/api/v1/perfumes"
    assert wire.requests[0].url.params["q"] == "Test House Test Perfume"
    assert len(wire.requests) == 1


def test_named_lookup_does_not_substitute_other_variants():
    wire = Wire(result(perfume(id="different-variant")))
    assert (
        run(
            wire,
            lambda catalog: catalog.lookup(
                "test-perfume", label="Test House · Test Perfume · Eau de parfum"
            ),
        )
        is None
    )
