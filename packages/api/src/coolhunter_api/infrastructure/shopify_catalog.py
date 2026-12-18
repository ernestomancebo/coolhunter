"""The CatalogSearch port backed by Shopify's Global Catalog, over its UCP MCP endpoint.

A thin JSON-RPC client rather than the `mcp` SDK: the catalog answers `tools/call`
with `structuredContent` and no `content`, which the SDK rejects. Each call is one
stateless POST; no `initialize` and no session id are needed.

Nothing here keeps product data, and the spans carry only the tool, a count and a
status: never a query, title, price or URL.
"""

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any

import httpx
import logfire

from coolhunter_api.application.ports import Clock
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    Gone,
    ProductRef,
)
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError

TOKEN_URL = "https://api.shopify.com/auth/access_token"
SEARCH_LIMIT = 24
TOOLS = ("search_catalog", "lookup_catalog")
_ARGUMENTS = ("catalog", "meta")
_TOKEN_LIFETIME = timedelta(minutes=55)
_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
# ISO 4217 minor-unit exponents other than 2: prices on the wire are in minor units
_EXPONENTS = {
    **dict.fromkeys(("JPY", "KRW", "CLP", "ISK", "VND", "UGX", "PYG", "XOF", "XAF"), 0),
    **dict.fromkeys(("BHD", "KWD", "OMR", "JOD", "TND"), 3),
}


def _exponent(currency: object) -> int:
    return _EXPONENTS.get(currency.upper(), 2) if isinstance(currency, str) else 2


def to_minor(amount: Decimal, currency: str | None) -> int:
    """An amount in the currency's minor units: 29.90 USD is 2990, 5000 JPY is 5000."""
    return int(amount.scaleb(_exponent(currency)))


def from_minor(minor: int | str, currency: str | None) -> Decimal:
    """Minor units as a Decimal at the currency's exponent: 2990 USD is 29.90."""
    exponent = _exponent(currency)
    return Decimal(minor).scaleb(-exponent).quantize(Decimal(1).scaleb(-exponent))


class ShopifyToken:
    """A client-credentials access token, fetched again 55 minutes after the last fetch."""

    def __init__(
        self, client: httpx.AsyncClient, api_key: str, secret: str, clock: Clock
    ) -> None:
        self._client = client
        self._api_key = api_key
        self._secret = secret
        self._clock = clock
        self._token: str | None = None
        self._fetched_at: datetime | None = None

    def __repr__(self) -> str:
        return "ShopifyToken()"

    async def bearer(self) -> str:
        now = self._clock.now()
        if (
            self._token is not None
            and self._fetched_at is not None
            and now - self._fetched_at < _TOKEN_LIFETIME
        ):
            return self._token
        try:
            response = await self._client.post(
                TOKEN_URL,
                json={
                    "client_id": self._api_key,
                    "client_secret": self._secret,
                    "grant_type": "client_credentials",
                },
            )
        except httpx.TimeoutException:
            raise CatalogBusy("catalog token: timeout") from None
        except httpx.HTTPError:
            raise UpstreamError("catalog token: transport error") from None
        if response.status_code != 200:
            raise UpstreamError(f"catalog token: HTTP {response.status_code}")
        try:
            token = response.json()["access_token"]
        except ValueError, KeyError, TypeError:
            raise UpstreamError("catalog token: invalid response") from None
        if not isinstance(token, str) or not token:
            raise UpstreamError("catalog token: invalid response")
        self._token, self._fetched_at = token, now
        return token


class ShopifyCatalog:
    """Search and lookup on the Global Catalog; one POST per call, no retry."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        profile_url: str,
        token: ShopifyToken | None,
        timeout: float = 8.0,
    ) -> None:
        self._client = client
        self._url = url
        self._profile_url = profile_url
        self._token = token
        self._timeout = timeout
        self._ids = count(1)

    def __repr__(self) -> str:
        return f"ShopifyCatalog(url={self._url!r})"

    async def search(
        self, query: str, filters: CatalogFilters, cursor: str | None = None
    ) -> CatalogPage:
        pagination: dict[str, Any] = {"limit": SEARCH_LIMIT}
        if cursor is not None:
            pagination["cursor"] = cursor
        catalog: dict[str, Any] = {
            "query": query,
            "pagination": pagination,
            "filters": _filters(filters),
        }
        if filters.currency:
            catalog["context"] = {"currency": filters.currency}
        content = await self._call_tool("search_catalog", catalog, _product_count)
        if content is None:
            return CatalogPage(products=(), cursor=None)
        pagination_out = _mapping(content.get("pagination"), "pagination")
        next_cursor = pagination_out.get("cursor")
        return CatalogPage(
            products=_products(content),
            cursor=next_cursor
            if pagination_out.get("has_next_page") and isinstance(next_cursor, str)
            else None,
        )

    async def lookup(
        self, refs: Sequence[ProductRef], country: str
    ) -> tuple[CatalogProduct | Gone, ...]:
        if not refs:
            return ()
        catalog = {
            "ids": [ref.variant_id or ref.product_id for ref in refs],
            "filters": {"ships_to": {"country": country}},
        }
        content = await self._call_tool("lookup_catalog", catalog, _product_count)
        if content is None:
            return tuple(Gone(ref=ref) for ref in refs)
        by_product: dict[str, CatalogProduct] = {}
        by_variant: dict[str, CatalogProduct] = {}
        for item in _products(content):
            by_product.setdefault(item.id, item)
            for variant in item.variants:
                by_variant.setdefault(variant.id, item)
        missing = _not_found(content, catalog["ids"])
        found: list[CatalogProduct | Gone] = []
        for ref, asked in zip(refs, catalog["ids"], strict=True):
            # a variant ref matches only its variant, never its product
            match = (
                by_variant.get(ref.variant_id)
                if ref.variant_id is not None
                else by_product.get(ref.product_id)
            )
            # a variant of another product is not the product asked for
            ok = match is not None and match.id == ref.product_id
            found.append(match if ok and asked not in missing else Gone(ref=ref))
        return tuple(found)

    async def check_tools(self) -> None:
        """Raise RuntimeError naming any tool or argument the catalog no longer offers."""
        found: dict[str, Any] = {}

        async def send() -> Any:
            body = await self._rpc("tools/list", {})
            for tool in body.get("tools") or ():
                if isinstance(tool, dict) and isinstance(tool.get("name"), str):
                    found[tool["name"]] = tool
            return None

        with logfire.span("catalog {tool}", tool="tools/list") as span:
            await self._traced(span, send, lambda _: len(found))
        problems = []
        for name in TOOLS:
            tool = found.get(name)
            if tool is None:
                problems.append(f"missing tool {name}")
                continue
            properties = (tool.get("inputSchema") or {}).get("properties") or {}
            problems.extend(
                f"{name} has no {key!r} argument"
                for key in _ARGUMENTS
                if key not in properties
            )
        if problems:
            raise RuntimeError("Shopify catalog: " + "; ".join(problems))

    async def _call_tool(
        self, tool: str, catalog: dict[str, Any], counted: Any
    ) -> Mapping[str, Any] | None:
        async def send() -> Mapping[str, Any] | None:
            body = await self._rpc(
                "tools/call",
                {
                    "name": tool,
                    "arguments": {
                        "meta": {"ucp-agent": {"profile": self._profile_url}},
                        "catalog": catalog,
                    },
                },
            )
            if body.get("isError"):
                _raise_tool_error(tool, body)
            content = body.get("structuredContent")
            return content if isinstance(content, dict) else None

        with logfire.span("catalog {tool}", tool=tool) as span:
            return await self._traced(span, send, counted)

    @staticmethod
    async def _traced(span: Any, send: Any, counted: Any) -> Any:
        try:
            answer = await send()
        except CatalogBusy:
            span.set_attribute("status", "busy")
            raise
        except UpstreamError:
            span.set_attribute("status", "error")
            raise
        span.set_attribute("count", counted(answer))
        span.set_attribute("status", "ok")
        return answer

    async def _rpc(self, method: str, params: dict[str, Any]) -> Mapping[str, Any]:
        headers = dict(_HEADERS)
        if self._token is not None:
            headers["Authorization"] = f"Bearer {await self._token.bearer()}"
        try:
            response = await self._client.post(
                self._url,
                json={
                    "jsonrpc": "2.0",
                    "id": next(self._ids),
                    "method": method,
                    "params": params,
                },
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise CatalogBusy(f"catalog {method}: timeout") from None
        except httpx.HTTPError:
            raise UpstreamError(f"catalog {method}: transport error") from None
        if response.status_code == 429:
            raise CatalogBusy(f"catalog {method}: rate limited")
        if response.status_code != 200:
            raise UpstreamError(f"catalog {method}: HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise UpstreamError(f"catalog {method}: invalid response") from None
        if not isinstance(body, dict):
            raise UpstreamError(f"catalog {method}: invalid response")
        error = body.get("error")
        if error is not None:
            message = error.get("message") if isinstance(error, dict) else None
            if isinstance(message, str) and "rate" in message.lower():
                raise CatalogBusy(f"catalog {method}: rate limited")
            code = error.get("code") if isinstance(error, dict) else None
            raise UpstreamError(f"catalog {method}: error {code}")
        result = body.get("result")
        return result if isinstance(result, dict) else {}


_GID = re.compile(r"gid://shopify/[A-Za-z]+/[A-Za-z0-9_-]+")
_ID_PATH = re.compile(r"\bids\[(\d+)\]")


def _not_found(content: Mapping[str, Any], asked: Sequence[str]) -> set[str]:
    """The asked-for ids a not_found message names, by id or by its ids[n] path."""
    missing: set[str] = set()
    for message in content.get("messages") or ():
        if not isinstance(message, dict) or message.get("code") != "not_found":
            continue
        for value in message.values():
            if not isinstance(value, str):
                continue
            missing.update(gid for gid in _GID.findall(value) if gid in asked)
            for index in _ID_PATH.findall(value):
                if int(index) < len(asked):
                    missing.add(asked[int(index)])
    return missing


def _raise_tool_error(tool: str, body: Mapping[str, Any]) -> None:
    """A result with isError: busy when its text names a rate limit or timeout."""
    texts = [
        text
        for part in body.get("content") or ()
        if isinstance(part, dict) and isinstance(text := part.get("text"), str)
    ]
    said = " ".join(texts).lower()
    if any(word in said for word in ("rate", "timeout", "timed out")):
        raise CatalogBusy(f"catalog {tool}: busy")
    # the text is Shopify's and may echo the request, so it is never kept
    raise UpstreamError(f"catalog {tool}: tool error")


def _filters(filters: CatalogFilters) -> dict[str, Any]:
    wire: dict[str, Any] = {
        "ships_to": {"country": filters.country},
        "available": True,
    }
    if filters.max_price is not None:
        wire["price"] = {"max": to_minor(filters.max_price, filters.currency)}
    attributes = [
        {"name": name, "values": list(values)}
        for name, values in (
            ("Size", filters.sizes),
            ("Color", filters.colours),
            ("Target gender", (filters.gender,) if filters.gender else ()),
        )
        if values
    ]
    if attributes:
        wire["attributes"] = attributes
    return wire


def _product_count(content: Mapping[str, Any] | None) -> int:
    products = content.get("products") if content is not None else None
    return len(products) if isinstance(products, list) else 0


def _products(content: Mapping[str, Any]) -> tuple[CatalogProduct, ...]:
    try:
        return tuple(_product(item) for item in content.get("products") or ())
    except KeyError, TypeError, ValueError, ArithmeticError:
        raise UpstreamError("catalog: unexpected product shape") from None


def _mapping(value: Any, what: str) -> Mapping[str, Any]:
    """A nested object, {} when absent; any other shape is the catalog's error."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise UpstreamError(f"catalog: unexpected {what} shape")
    return value


def _list(value: Any, what: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise UpstreamError(f"catalog: unexpected {what} shape")
    return value


def _product(item: Mapping[str, Any]) -> CatalogProduct:
    media = _list(item.get("media"), "media")
    return CatalogProduct(
        id=item["id"],
        title=item["title"],
        image_url=_mapping(media[0], "media")["url"] if media else None,
        variants=tuple(
            _variant(_mapping(variant, "variant"))
            for variant in _list(item.get("variants"), "variants")
        ),
    )


def _variant(item: Mapping[str, Any]) -> CatalogVariant:
    price = _mapping(item["price"], "price")
    currency = price["currency"]
    return CatalogVariant(
        id=item["id"],
        title=item["title"],
        price=from_minor(price["amount"], currency),
        currency=currency,
        available=bool(
            _mapping(item.get("availability"), "availability").get("available")
        ),
        seller=_mapping(item.get("seller"), "seller").get("name") or "",
        url=item["url"],
        options={
            option["name"]: option["label"]
            for option in (
                _mapping(o, "option") for o in _list(item.get("options"), "options")
            )
        },
    )
