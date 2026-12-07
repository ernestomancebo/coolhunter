"""The ShoppingSearch port backed by SerpAPI's Google Shopping engine."""

import asyncio
import re
from decimal import Decimal
from typing import Any

import httpx
from pydantic import SecretStr
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.domain.listing import Listing
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import SearchFailed
from coolhunter_api.platform.links import encode_link

URL = "https://serpapi.com/search.json"
_ATTEMPTS = 3
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_ISO_LEADING = re.compile(r"^\s*([A-Z]{3})\b")
_ISO_TRAILING = re.compile(r"\b([A-Z]{3})\s*$")


class _Retryable(Exception):
    """A response worth another attempt (429 or 5xx); carries nothing."""


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class SerpApiSearch:
    """Google Shopping through SerpAPI; the API key never leaves the request params."""

    def __init__(
        self,
        api_key: SecretStr,
        client: httpx.AsyncClient,
        timeout: float,
        engine: str = "google_shopping",
    ) -> None:
        self.engine = engine
        self._api_key = api_key
        self._client = client
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"SerpApiSearch(engine={self.engine!r})"

    async def search(self, query: str, gl: str, hl: str) -> tuple[Listing, ...]:
        retrying = AsyncRetrying(
            retry=retry_if_exception_type((httpx.TransportError, _Retryable)),
            stop=stop_after_attempt(_ATTEMPTS),
            wait=wait_exponential_jitter(multiplier=0.5, max=4),
            sleep=lambda seconds: _pause(seconds),
            reraise=True,
        )
        try:
            body = await retrying(self._fetch, query, gl, hl)
        except Exception as error:  # noqa: BLE001 - every failure is the same empty SearchFailed, never chained
            raise to_upstream(error, SearchFailed) from None
        return () if _no_results(body) else _listings(body)

    async def _fetch(self, query: str, gl: str, hl: str) -> dict[str, Any]:
        response = await self._client.get(
            URL,
            params={
                "engine": self.engine,
                "q": query,
                "gl": gl,
                "hl": hl,
                "api_key": self._api_key.get_secret_value(),
            },
            timeout=self._timeout,
        )
        status = response.status_code
        if status == 429 or status >= 500:
            raise _Retryable
        if status != 200:
            raise ValueError("unexpected status")
        body = response.json()
        if not isinstance(body, dict) or (body.get("error") and not _no_results(body)):
            raise ValueError("search error")
        return body


def _no_results(body: dict[str, Any]) -> bool:
    """SerpAPI answers 200 with this error when Google Shopping found nothing."""
    error = body.get("error")
    return isinstance(error, str) and "returned any results" in error.lower()


def _listings(body: dict[str, Any]) -> tuple[Listing, ...]:
    listings = []
    for index, entry in enumerate(body.get("shopping_results") or []):
        link = entry.get("product_link") or entry.get("link")
        thumbnail = entry.get("thumbnail") or entry.get("serpapi_thumbnail")
        if not link or not thumbnail:
            continue
        extracted = entry.get("extracted_price")
        listings.append(
            Listing(
                title=str(entry.get("title", "")),
                price=None if extracted is None else Decimal(str(extracted)),
                currency=_currency(entry.get("price")),
                merchant=entry.get("source"),
                thumbnail_url=thumbnail,
                link=encode_link(link),
                position=entry.get("position") or index + 1,
            )
        )
    return tuple(listings)


def _currency(price: Any) -> str | None:
    """The ISO code for a display price: a symbol first, else a leading or trailing 3-letter code."""
    if not isinstance(price, str):
        return None
    for symbol, code in _SYMBOLS.items():
        if symbol in price:
            return code
    match = _ISO_LEADING.match(price) or _ISO_TRAILING.search(price)
    return match.group(1) if match else None
