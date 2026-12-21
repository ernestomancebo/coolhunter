"""ShopifyCatalog and ShopifyToken on httpx.MockTransport, with hand-written fixtures."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogProduct,
    Gone,
    ProductRef,
)
from coolhunter_api.infrastructure.shopify_catalog import (
    TOKEN_URL,
    ShopifyCatalog,
    ShopifyToken,
)
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError
from coolhunter_api.testing import FakeClock

URL = "https://catalog.test/api/ucp/mcp"
PROFILE = "https://agent.test/.well-known/ucp/profile.json"
API_KEY = "test-client-id"
SECRET = "test-client-secret"


def variant(n: int, *, amount: int = 14800, available: bool = True) -> dict:
    return {
        "id": f"gid://shopify/ProductVariant/test-{n}",
        "title": f"Fake variant {n}",
        "url": f"https://shop.test/products/fake-{n}",
        "checkout_url": f"https://shop.test/cart/fake-{n}",
        "price": {"amount": amount, "currency": "USD"},
        "availability": {"available": available},
        "seller": {
            "name": "Fake Shop",
            "domain": "shop.test",
            "id": "gid://shopify/Shop/test-1",
            "url": "https://shop.test",
            "links": [],
        },
        "options": [
            {"name": "Color", "label": "Navy"},
            {"name": "Size", "label": "M"},
        ],
    }


def product(n: int, *, media: bool = True, variants: list | None = None) -> dict:
    return {
        "id": f"gid://shopify/p/test-{n}",
        "title": f"Fake product {n}",
        "media": (
            [
                {
                    "type": "image",
                    "url": f"https://img.test/fake-{n}.jpg",
                    "alt_text": "a fake",
                }
            ]
            if media
            else []
        ),
        "variants": variants if variants is not None else [variant(n)],
        "price_range": {},
        "options": [],
    }


def result(products: list, *, has_next: bool = False, messages: list | None = None):
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "structuredContent": {
                "ucp": {"version": "2026-08-25"},
                "products": products,
                "messages": messages or [],
                "pagination": {
                    "has_next_page": has_next,
                    "total_count": 100,
                    "cursor": "cursor-2",
                },
            }
        },
    }


class Wire:
    """Records requests and answers each with the next response (or exception)."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer(request)
        return answer

    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


def ok(body: dict) -> httpx.Response:
    return httpx.Response(200, json=body)


US = CatalogFilters(country="US")


def run(wire: Wire, call, *, token_factory=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
            token = token_factory(client) if token_factory else None
            catalog = ShopifyCatalog(client, URL, PROFILE, token)
            return await call(catalog)

    return asyncio.run(go())


def test_search_sends_meta_filters_and_limit():
    wire = Wire(ok(result([])))
    filters = CatalogFilters(
        country="US",
        max_price=Decimal(80),
        currency="USD",
        sizes=("M",),
        colours=("Navy", "Blue"),
        gender="Female",
    )
    run(wire, lambda c: c.search("linen shirt", filters))

    request = wire.requests[0]
    assert request.method == "POST"
    assert str(request.url) == URL
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept"] == "application/json, text/event-stream"
    assert "authorization" not in request.headers
    body = wire.bodies()[0]
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "tools/call"
    assert body["params"]["name"] == "search_catalog"
    arguments = body["params"]["arguments"]
    assert arguments["meta"] == {"ucp-agent": {"profile": PROFILE}}
    assert arguments["catalog"] == {
        "query": "linen shirt",
        "pagination": {"limit": 24},
        "filters": {
            "ships_to": {"country": "US"},
            "available": True,
            "price": {"max": 8000},
            "attributes": [
                {"name": "Size", "values": ["M"]},
                {"name": "Color", "values": ["Navy", "Blue"]},
                {"name": "Target gender", "values": ["Female"]},
            ],
        },
        "context": {"currency": "USD"},
    }


def test_search_leaves_out_empty_filters_and_sends_the_cursor():
    wire = Wire(ok(result([])))
    run(wire, lambda c: c.search("linen shirt", US, cursor="cursor-1"))

    catalog = wire.bodies()[0]["params"]["arguments"]["catalog"]
    assert catalog == {
        "query": "linen shirt",
        "pagination": {"limit": 24, "cursor": "cursor-1"},
        "filters": {"ships_to": {"country": "US"}, "available": True},
    }


def test_search_sends_currency_context_without_a_price_cap():
    wire = Wire(ok(result([])))
    filters = CatalogFilters(country="CA", currency="CAD")
    run(wire, lambda c: c.search("linen shirt", filters))

    catalog = wire.bodies()[0]["params"]["arguments"]["catalog"]
    assert catalog["context"] == {"currency": "CAD"}
    assert "price" not in catalog["filters"]


def test_search_maps_products_and_cursor():
    second = product(
        2,
        media=False,
        variants=[variant(2, amount=1999, available=False), variant(3, amount=2500)],
    )
    wire = Wire(ok(result([product(1), second], has_next=True)))
    page = run(wire, lambda c: c.search("linen shirt", US))

    assert page.cursor == "cursor-2"
    first, other = page.products
    assert first.id == "gid://shopify/p/test-1"
    assert first.title == "Fake product 1"
    assert first.image_url == "https://img.test/fake-1.jpg"
    (only,) = first.variants
    assert only.id == "gid://shopify/ProductVariant/test-1"
    assert only.title == "Fake variant 1"
    assert only.price == Decimal(148)
    assert only.currency == "USD"
    assert only.available is True
    assert only.seller == "Fake Shop"
    assert only.url == "https://shop.test/products/fake-1"
    assert dict(only.options) == {"Color": "Navy", "Size": "M"}
    assert other.image_url is None
    assert [v.price for v in other.variants] == [Decimal("19.99"), Decimal(25)]
    assert other.variants[0].available is False


def test_structured_garment_options_reach_ranking_and_inferred_text_does_not():
    # the probe found no brand, vendor or material field: only variant options
    # (Color, Size, Fit, ...) are structured; description and metadata are
    # provider-inferred text, never kept as evidence
    item = variant(1)
    item["options"] = [
        {"name": "Color", "label": "Black"},
        {"name": "Fit", "label": "Relaxed"},
    ]
    item["description"] = {"plain": "Invented leather-free text"}
    wired = product(1, variants=[item])
    wired["description"] = {"plain": "Invented text"}
    wired["metadata"] = {"top_features": ["Invented"], "unique_selling_points": []}
    wire = Wire(ok(result([wired])))
    (found,) = run(wire, lambda c: c.search("jacket", US)).products

    (only,) = found.variants
    assert dict(only.options) == {"Color": "Black", "Fit": "Relaxed"}
    # the seller is the retailer; nothing names a brand
    assert only.seller == "Fake Shop"
    assert "brand" not in CatalogProduct.model_fields
    assert "description" not in CatalogProduct.model_fields


def test_search_without_next_page_has_no_cursor():
    wire = Wire(ok(result([product(1)], has_next=False)))
    page = run(wire, lambda c: c.search("linen shirt", US))
    assert page.cursor is None
    assert len(page.products) == 1


def test_result_without_structured_content_is_an_empty_page():
    wire = Wire(ok({"jsonrpc": "2.0", "id": 1, "result": {}}))
    page = run(wire, lambda c: c.search("linen shirt", US))
    assert page.products == ()
    assert page.cursor is None


def test_lookup_marks_missing_as_gone_in_order():
    refs = [
        ProductRef(product_id="gid://shopify/p/test-1", variant_id=None),
        ProductRef(product_id="gid://shopify/p/test-9", variant_id=None),
        ProductRef(
            product_id="gid://shopify/p/test-2",
            variant_id="gid://shopify/ProductVariant/test-2",
        ),
        ProductRef(
            product_id="gid://shopify/p/test-8",
            variant_id="gid://shopify/ProductVariant/test-8",
        ),
    ]
    not_found = {
        "type": "info",
        "code": "not_found",
        "content": "gid://shopify/ProductVariant/test-8",
    }
    # Shopify answers in its own order
    wire = Wire(ok(result([product(2), product(1)], messages=[not_found])))
    found = run(wire, lambda c: c.lookup(refs, "GB"))

    body = wire.bodies()[0]
    assert body["params"]["name"] == "lookup_catalog"
    assert body["params"]["arguments"]["meta"] == {"ucp-agent": {"profile": PROFILE}}
    assert body["params"]["arguments"]["catalog"] == {
        "ids": [
            "gid://shopify/p/test-1",
            "gid://shopify/p/test-9",
            "gid://shopify/ProductVariant/test-2",
            "gid://shopify/ProductVariant/test-8",
        ],
        "filters": {"ships_to": {"country": "GB"}},
    }
    assert isinstance(found[0], CatalogProduct)
    assert found[0].id == "gid://shopify/p/test-1"
    assert found[1] == Gone(ref=refs[1])
    assert isinstance(found[2], CatalogProduct)
    assert found[2].id == "gid://shopify/p/test-2"
    assert found[3] == Gone(ref=refs[3])


def test_lookup_marks_a_not_found_variant_gone_even_when_its_product_returns():
    refs = [
        ProductRef(
            product_id="gid://shopify/p/test-1",
            variant_id="gid://shopify/ProductVariant/test-1",
        ),
        ProductRef(
            product_id="gid://shopify/p/test-1",
            variant_id="gid://shopify/ProductVariant/test-2",
        ),
    ]
    not_found = {
        "type": "info",
        "code": "not_found",
        "content": "gid://shopify/ProductVariant/test-2",
    }
    wire = Wire(ok(result([product(1)], messages=[not_found])))
    found = run(wire, lambda c: c.lookup(refs, "US"))

    assert isinstance(found[0], CatalogProduct)
    assert found[0].id == "gid://shopify/p/test-1"
    assert found[1] == Gone(ref=refs[1])


def test_lookup_matches_a_variant_ref_only_by_its_variant():
    # the product comes back without the asked-for variant and no message says why
    ref = ProductRef(
        product_id="gid://shopify/p/test-1",
        variant_id="gid://shopify/ProductVariant/test-7",
    )
    wire = Wire(ok(result([product(1)])))
    assert run(wire, lambda c: c.lookup([ref], "US")) == (Gone(ref=ref),)


def test_lookup_never_resolves_a_variant_to_another_product():
    # product 1 asked, but the variant belongs to product 2
    ref = ProductRef(
        product_id="gid://shopify/p/test-1",
        variant_id="gid://shopify/ProductVariant/test-2",
    )
    wire = Wire(ok(result([product(2)])))
    assert run(wire, lambda c: c.lookup([ref], "US")) == (Gone(ref=ref),)


def test_lookup_marks_a_not_found_product_gone():
    ref = ProductRef(product_id="gid://shopify/p/test-1", variant_id=None)
    not_found = {
        "type": "info",
        "code": "not_found",
        "path": "$.ids[0]",
        "content": "gid://shopify/p/test-1",
    }
    wire = Wire(ok(result([product(1)], messages=[not_found])))
    assert run(wire, lambda c: c.lookup([ref], "US")) == (Gone(ref=ref),)


def test_lookup_of_nothing_makes_no_call():
    wire = Wire(ok(result([])))
    assert run(wire, lambda c: c.lookup([], "US")) == ()
    assert wire.requests == []


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(429),
        ok(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {"code": -32000, "message": "Rate limited"},
            }
        ),
        httpx.ReadTimeout("slow"),
        httpx.ConnectTimeout("slow"),
    ],
)
def test_rate_limit_and_timeout_raise_catalog_busy(answer):
    with pytest.raises(CatalogBusy):
        run(Wire(answer), lambda c: c.search("linen shirt", US))


@pytest.mark.parametrize(
    "answer",
    [
        ok(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {"code": -32602, "message": "Invalid params"},
            }
        ),
        httpx.Response(500),
        httpx.Response(200, text="not json"),
        httpx.ConnectError("down"),
    ],
)
def test_rpc_error_raises_upstream(answer):
    with pytest.raises(UpstreamError) as caught:
        run(
            Wire(answer),
            lambda c: c.lookup(
                [ProductRef(product_id="gid://shopify/p/test-1", variant_id=None)], "US"
            ),
        )
    assert not isinstance(caught.value, CatalogBusy)


def tool_error(text: str) -> httpx.Response:
    return ok(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"isError": True, "content": [{"type": "text", "text": text}]},
        }
    )


@pytest.mark.parametrize(
    "text", ["Rate limit exceeded", "Request timed out", "Timeout"]
)
def test_tool_error_about_rate_or_time_raises_catalog_busy(text):
    with pytest.raises(CatalogBusy):
        run(Wire(tool_error(text)), lambda c: c.search("linen shirt", US))


def test_tool_error_raises_upstream():
    with pytest.raises(UpstreamError) as caught:
        run(
            Wire(tool_error("Invalid catalog id")),
            lambda c: c.search("linen shirt", US),
        )
    assert not isinstance(caught.value, CatalogBusy)


def test_tool_error_with_structured_content_still_raises():
    body = result([product(1)])
    body["result"]["isError"] = True
    with pytest.raises(UpstreamError):
        run(Wire(ok(body)), lambda c: c.search("linen shirt", US))


def token_answer(token: str):
    return ok({"access_token": token, "token_type": "Bearer", "expires_in": 3600})


def test_token_sent_and_refreshed_after_55_minutes():
    clock = FakeClock(datetime(2026, 12, 13, 12, tzinfo=UTC))

    def answer(request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            issued = sum(1 for r in wire.requests if str(r.url) == TOKEN_URL)
            return token_answer(f"token-{issued}")
        return ok(result([]))

    wire = Wire(answer)

    async def calls(catalog):
        await catalog.search("a", US)
        clock.advance(54 * 60)
        await catalog.search("b", US)
        clock.advance(60)
        await catalog.search("c", US)

    run(
        wire,
        calls,
        token_factory=lambda client: ShopifyToken(client, API_KEY, SECRET, clock),
    )

    token_requests = [r for r in wire.requests if str(r.url) == TOKEN_URL]
    assert len(token_requests) == 2
    assert token_requests[0].method == "POST"
    assert json.loads(token_requests[0].content) == {
        "client_id": API_KEY,
        "client_secret": SECRET,
        "grant_type": "client_credentials",
    }
    searches = [r for r in wire.requests if str(r.url) == URL]
    assert [r.headers["authorization"] for r in searches] == [
        "Bearer token-1",
        "Bearer token-1",
        "Bearer token-2",
    ]


def test_token_failure_raises_upstream_without_the_secret():
    clock = FakeClock(datetime(2026, 12, 13, 12, tzinfo=UTC))
    wire = Wire(httpx.Response(401, text="bad credentials"))
    with pytest.raises(UpstreamError) as caught:
        run(
            wire,
            lambda c: c.search("a", US),
            token_factory=lambda client: ShopifyToken(client, API_KEY, SECRET, clock),
        )
    assert SECRET not in str(caught.value)
    assert all(str(r.url) == TOKEN_URL for r in wire.requests)


def test_no_key_sends_no_authorization():
    wire = Wire(ok(result([])))
    run(wire, lambda c: c.search("a", US))
    assert "authorization" not in wire.requests[0].headers


def tools(*names: str, properties=("catalog", "meta")) -> httpx.Response:
    return ok(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "tools": [
                    {
                        "name": name,
                        "inputSchema": {
                            "type": "object",
                            "properties": {p: {"type": "object"} for p in properties},
                        },
                    }
                    for name in names
                ]
            },
        }
    )


def test_check_tools_passes_when_both_tools_take_catalog_and_meta():
    wire = Wire(tools("search_catalog", "get_product", "lookup_catalog"))
    run(wire, lambda c: c.check_tools())
    assert wire.bodies()[0]["method"] == "tools/list"


def test_check_tools_names_missing_tool():
    wire = Wire(tools("search_catalog", "get_product"))
    with pytest.raises(RuntimeError, match="lookup_catalog"):
        run(wire, lambda c: c.check_tools())


def test_check_tools_names_missing_property():
    wire = Wire(tools("search_catalog", "lookup_catalog", properties=("catalog",)))
    with pytest.raises(RuntimeError, match="meta"):
        run(wire, lambda c: c.check_tools())


@pytest.fixture(autouse=True)
def catalog_spans(monkeypatch):
    """A local Logfire instance: the global one stays unconfigured for other tests."""
    import logfire
    from coolhunter_api.infrastructure import shopify_catalog
    from logfire.testing import TestExporter
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    exporter = TestExporter()
    local = logfire.configure(
        local=True,
        send_to_logfire=False,
        console=False,
        additional_span_processors=[SimpleSpanProcessor(exporter)],
    )
    monkeypatch.setattr(shopify_catalog, "logfire", local)
    return exporter


def test_spans_carry_no_product_fields(catalog_spans):
    wire = Wire(ok(result([product(1), product(2)], has_next=True)))
    run(wire, lambda c: c.search("secret query words", US))
    busy = Wire(httpx.Response(429))
    with pytest.raises(CatalogBusy):
        run(
            busy,
            lambda c: c.lookup(
                [ProductRef(product_id="gid://shopify/p/test-1", variant_id=None)], "US"
            ),
        )

    spans = [
        span
        for span in catalog_spans.exported_spans_as_dict()
        if span["name"].startswith("catalog")
    ]
    assert [span["name"] for span in spans] == [
        "catalog {tool}",
        "catalog {tool}",
    ]
    ours = [
        {
            k: v
            for k, v in span["attributes"].items()
            if not k.startswith(("logfire.", "code."))
        }
        for span in spans
    ]
    for attributes in ours:
        assert set(attributes) <= {"tool", "count", "status"}
    assert ours[0] == {"tool": "search_catalog", "count": 2, "status": "ok"}
    assert ours[1]["tool"] == "lookup_catalog"
    assert ours[1]["status"] == "busy"
    rendered = json.dumps(catalog_spans.exported_spans_as_dict())
    for leaked in ("secret query words", "Fake product", "Fake Shop", "shop.test"):
        assert leaked not in rendered


def test_container_builds_the_catalog_and_closes_its_client(clean_env):
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
    from coolhunter_api.platform.settings import Settings

    keyless = ShopperAdaptersContainer(settings=Settings(_env_file=None))
    catalog = keyless.catalog()
    assert isinstance(catalog, ShopifyCatalog)
    assert catalog._token is None
    assert len(keyless.closers()) == 1

    keyed = ShopperAdaptersContainer(
        settings=Settings(
            _env_file=None, shopify_api_key=API_KEY, shopify_client_secret=SECRET
        )
    )
    assert isinstance(keyed.catalog()._token, ShopifyToken)
    half = ShopperAdaptersContainer(
        settings=Settings(_env_file=None, shopify_api_key=API_KEY)
    )
    assert half.catalog()._token is None
    empty = ShopperAdaptersContainer(
        settings=Settings(_env_file=None, shopify_api_key="", shopify_client_secret="")
    )
    assert empty.catalog()._token is None
    for container in (keyless, keyed, half, empty):
        for close in container.closers():
            asyncio.run(close())


def _priced(amount: int, currency: str) -> dict:
    item = variant(1, amount=amount)
    item["price"] = {"amount": amount, "currency": currency}
    return item


@pytest.mark.parametrize(
    ("amount", "currency", "shown"),
    [
        (2990, "USD", "29.90"),
        (3000, "EUR", "30.00"),
        (5000, "JPY", "5000"),
        (12345, "KWD", "12.345"),
    ],
)
def test_prices_use_the_currencys_minor_unit(amount, currency, shown):
    wire = Wire(ok(result([product(1, variants=[_priced(amount, currency)])])))
    page = run(wire, lambda c: c.search("linen shirt", US))

    (only,) = page.products[0].variants
    assert str(only.price) == shown


@pytest.mark.parametrize(
    ("max_price", "currency", "minor"),
    [
        (Decimal(5000), "JPY", 5000),
        (Decimal("29.90"), "USD", 2990),
        (Decimal("12.345"), "BHD", 12345),
        (Decimal(80), None, 8000),
    ],
)
def test_a_budget_is_sent_in_the_currencys_minor_units(max_price, currency, minor):
    wire = Wire(ok(result([])))
    filters = CatalogFilters(country="JP", max_price=max_price, currency=currency)
    run(wire, lambda c: c.search("linen shirt", filters))

    sent = wire.bodies()[0]["params"]["arguments"]["catalog"]["filters"]
    assert sent["price"] == {"max": minor}


@pytest.mark.parametrize(
    "content",
    [
        {"products": [], "pagination": "cursor-2"},
        {"products": [], "pagination": ["cursor-2"]},
        {"products": [{**product(1), "media": "https://img.test/x.jpg"}]},
        {"products": [product(1, variants=[{**variant(1), "availability": "yes"}])]},
        {"products": [product(1, variants=[{**variant(1), "seller": "Fake Shop"}])]},
        {"products": [product(1, variants=[{**variant(1), "price": 1499}])]},
        {"products": [product(1, variants=[{**variant(1), "options": ["M"]}])]},
    ],
)
def test_a_malformed_shape_raises_upstream(content):
    wire = Wire(
        ok({"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": content}})
    )
    with pytest.raises(UpstreamError):
        run(wire, lambda c: c.search("linen shirt", US))
