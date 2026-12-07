"""SerpApiSearch: response mapping, request shape, retries and key hygiene, on httpx.MockTransport."""

import asyncio
import json
import warnings
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from coolhunter_api.infrastructure import serpapi as module
from coolhunter_api.infrastructure.serpapi import SerpApiSearch
from coolhunter_api.platform.errors import SearchFailed
from pydantic import SecretStr

KEY = "sk-secret-key-123"
BODY = json.loads(
    (Path(__file__).parent / "fixtures" / "serpapi_google_shopping.json").read_text()
)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []

    async def pause(seconds):
        slept.append(seconds)

    monkeypatch.setattr(module, "_pause", pause)
    return slept


def run(handler, query="blue denim jacket"):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            search = SerpApiSearch(SecretStr(KEY), client, timeout=5.0)
            return await search.search(query, "us", "en")

    return asyncio.run(go())


def ok(request):
    return httpx.Response(200, json=BODY)


def test_maps_fixture_to_listings():
    listings = run(ok)
    assert [item.position for item in listings] == [1, 2, 3]
    first = listings[0]
    assert first.title == "Classic Blue Denim Jacket"
    assert first.price == Decimal("49.99")
    assert first.currency == "USD"
    assert first.merchant == "Example Outfitters"
    assert first.link == "https://shop.example.com/products/denim-jacket"
    assert first.thumbnail_url == "https://img.example.com/thumbs/denim-jacket.jpg"
    assert listings[1].link == "https://shop.example.com/products/trucker"
    third = listings[2]
    assert third.thumbnail_url == "https://serpapi.test/thumbnails/indigo.jpg"
    assert (third.price, third.currency) == (Decimal("59.0"), "EUR")


def test_missing_price_is_none():
    listing = run(ok)[1]
    assert listing.price is None
    assert listing.currency is None


def test_drops_entries_without_thumbnail_or_link():
    assert "Mystery Jacket With No Link" not in [item.title for item in run(ok)]


def test_request_has_expected_params_and_no_key_in_error():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(500, text=f"boom {request.url}")

    with pytest.raises(SearchFailed) as raised:
        run(handler)
    request = seen[0]
    assert request.url.host == "serpapi.com"
    assert request.url.path == "/search.json"
    assert dict(request.url.params) == {
        "engine": "google_shopping",
        "q": "blue denim jacket",
        "gl": "us",
        "hl": "en",
        "api_key": KEY,
    }
    assert len(seen) == 3
    assert KEY not in str(raised.value) + repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


def test_transport_error_hides_key_and_retries():
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(SearchFailed) as raised:
        run(handler)
    assert len(calls) == 3
    assert KEY not in str(raised.value) + repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


def test_error_body_raises_search_failed():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"error": f"Invalid API key {KEY}"})

    with pytest.raises(SearchFailed) as raised:
        run(handler)
    assert len(calls) == 1
    assert str(raised.value) == ""


@pytest.mark.parametrize(
    "message",
    [
        "Google hasn't returned any results for this query.",
        "GOOGLE HASN'T RETURNED ANY RESULTS FOR THIS QUERY.",
    ],
)
def test_no_results_error_is_an_empty_result(message):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"error": message})

    assert run(handler) == ()
    assert len(calls) == 1


def test_body_without_shopping_results_is_an_empty_result():
    assert run(lambda request: httpx.Response(200, json={"search_metadata": {}})) == ()


@pytest.mark.parametrize("error", ["Invalid API key", "Your account has run out"])
def test_other_errors_still_fail(error):
    with pytest.raises(SearchFailed) as raised:
        run(lambda request: httpx.Response(200, json={"error": error}))
    assert raised.value.__cause__ is None


def test_429_then_200_retries(no_sleep):
    responses = [httpx.Response(429), httpx.Response(200, json=BODY)]

    def handler(request):
        return responses.pop(0)

    assert len(run(handler)) == 3
    assert len(no_sleep) == 1


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failure_does_not_retry(status):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status)

    with pytest.raises(SearchFailed):
        run(handler)
    assert len(calls) == 1


def test_repr_does_not_contain_the_key():
    client = httpx.AsyncClient()
    search = SerpApiSearch(SecretStr(KEY), client, timeout=5.0)
    assert KEY not in repr(search) + str(search)
    assert search.engine == "google_shopping"


@pytest.mark.parametrize(
    ("text", "currency"),
    [
        ("$49.99", "USD"),
        ("£5", "GBP"),
        ("¥1,000", "JPY"),
        ("CHF 20.00", "CHF"),
        ("20.00 SEK", "SEK"),
        ("20", None),
    ],
)
def test_currency_parsing(text, currency):
    assert module._currency(text) == currency


def test_retry_emits_no_deprecation_warning():
    responses = [httpx.Response(429), httpx.Response(200, json=BODY)]
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert len(run(lambda request: responses.pop(0))) == 3


def _link_body(link):
    entry = {
        "title": "t",
        "thumbnail": "https://img.example/t.jpg",
        "product_link": link,
    }
    return {"shopping_results": [entry]}


def _link_of(link):
    body = _link_body(link)
    return run(lambda request: httpx.Response(200, json=body))[0].link


def test_spaces_in_product_link_query_are_encoded():
    raw = "https://www.google.com/search?ibp=oshop&q=blue denim jacket&hl=en#a b"
    out = _link_of(raw)
    assert (
        out
        == "https://www.google.com/search?ibp=oshop&q=blue%20denim%20jacket&hl=en#a%20b"
    )
    assert not any(c.isspace() for c in out)


def test_already_encoded_link_is_unchanged():
    link = "https://www.google.com/search?q=blue%20denim+jacket&x=%2F"
    assert _link_of(link) == link
