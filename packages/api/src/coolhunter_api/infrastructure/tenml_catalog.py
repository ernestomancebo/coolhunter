"""The 10ML fragrance catalog, with bounded retries, cooldown and caching."""

import asyncio
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
import structlog
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import FragranceCatalogUnavailable

DEFAULT_URL = "https://mcp.10ml.com/api/v1"
ATTRIBUTION_URL = "https://10ml.com/perfume-api"
_ATTEMPT_TIMEOUT = 2.0
_OPERATION_TIMEOUT = 8.0
_MAX_CACHE_ENTRIES = 2000
_CACHE_TTL = 300
_TRANSIENT = frozenset({408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})
_ID = re.compile(r"^[a-zA-Z0-9_-]{1,120}$")
_CONCENTRATIONS = {
    "EDP": "Eau de parfum",
    "EDT": "Eau de toilette",
    "EDC": "Eau de cologne",
    "EXTRAIT": "Extrait",
    "PARFUM": "Parfum",
}
_log = structlog.get_logger(__name__)
_now = time.monotonic


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class _Transient(Exception):
    def __init__(self, status: int, retry_after: float | None = None):
        self.status = status
        self.retry_after = retry_after


type _Result = tuple[FragranceProfile, ...] | FragranceProfile | None
type _Key = tuple[str, tuple[tuple[str, str], ...]]


@dataclass
class _Flight:
    task: asyncio.Task[_Result]
    waiters: int = 0


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        if value.strip().isdigit():
            return float(int(value))
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0.0, (date - datetime.now(UTC)).total_seconds())
    except TypeError, ValueError, OverflowError:
        return None


def _ttl(headers: httpx.Headers) -> float:
    directives = headers.get("cache-control", "").lower().split(",")
    max_age = _CACHE_TTL
    for raw in directives:
        directive, _, value = raw.strip().partition("=")
        if directive in {"no-store", "no-cache"}:
            return 0
        if directive == "max-age" and value.strip('"').isdigit():
            max_age = min(max_age, int(value.strip('"')))
    age = headers.get("age", "0")
    return max(0, max_age - (int(age) if age.isdigit() else 0))


def _safe_link(links: Any) -> str:
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, dict) or link.get("type") != "try":
                continue
            url = link.get("url")
            if not isinstance(url, str):
                continue
            try:
                parsed = urlsplit(url)
                host = parsed.hostname or ""
                if (
                    parsed.scheme == "https"
                    and (host == "10ml.com" or host.endswith(".10ml.com"))
                    and parsed.username is None
                    and parsed.password is None
                    and parsed.port in (None, 443)
                ):
                    return url
            except ValueError:
                continue
    return ATTRIBUTION_URL


def _profile(item: Any) -> FragranceProfile:
    if not isinstance(item, dict):
        raise TypeError("invalid fragrance")
    fields = {key: item[key] for key in FragranceProfile.model_fields if key in item}
    for key in ("id", "house", "name"):
        if not isinstance(fields.get(key), str) or not fields[key].strip():
            raise ValueError("missing identity")
    if not _ID.fullmatch(fields["id"]):
        raise ValueError("invalid fragrance id")
    concentration = fields.get("concentration")
    if isinstance(concentration, str):
        fields["concentration"] = _CONCENTRATIONS.get(
            concentration.upper(), concentration
        )
    fields["source_url"] = _safe_link(item.get("links"))
    return FragranceProfile.model_validate(fields)


def _results(body: dict, *, nested: bool = False) -> tuple[FragranceProfile, ...]:
    items = body.get("results")
    if not isinstance(items, list):
        raise TypeError("invalid results")
    return tuple(_profile(item["perfume"] if nested else item) for item in items)


def _uncovered(body: dict) -> bool:
    error = body.get("error")
    return (
        isinstance(error, dict)
        and error.get("code") == "invalid_request"
        and "not covered by the 10ML Fragrance Index" in str(error.get("message", ""))
        and body.get("total") == 0
    )


class TenMLCatalog:
    def __init__(self, client: httpx.AsyncClient, api_url: str = DEFAULT_URL) -> None:
        self._client = client
        self._url = str(api_url).rstrip("/")
        self._slots = asyncio.Semaphore(3)
        self._cooldown_until = 0.0
        self._cache: OrderedDict[_Key, tuple[float, _Result]] = OrderedDict()
        self._flights: dict[_Key, _Flight] = {}

    async def search(
        self,
        query: str | None = None,
        accord: str | None = None,
        occasion: str | None = None,
        *,
        limit: int = 15,
    ) -> tuple[FragranceProfile, ...]:
        params = {"limit": str(max(1, min(20, limit))), "format": "detailed"}
        for key, value in (("q", query), ("accords", accord), ("occasion", occasion)):
            if value and value.strip():
                params[key] = " ".join(value.split())
        response = await self._get("perfumes", params, _results)
        assert isinstance(response, tuple)
        return response

    async def lookup(
        self, provider_id: str, *, label: str | None = None
    ) -> FragranceProfile | None:
        if not _ID.fullmatch(provider_id):
            return None
        if label:
            # 10ML has returned 404 for an ID published in its own search results.
            # Resolve by the selected house and name, but require identity equality.
            query = " ".join(part.strip() for part in label.split("·")[:2])
            profiles = await self.search(query=query, limit=20)
            return next((item for item in profiles if item.id == provider_id), None)

        def parse(body: dict) -> FragranceProfile | None:
            found = body.get("found")
            if found is False:
                return None
            if found is not True:
                raise ValueError("invalid lookup")
            item = _profile(body.get("perfume"))
            return item if item.id == provider_id else None

        response = await self._get(
            f"perfumes/{quote(provider_id, safe='')}",
            {"format": "detailed"},
            parse,
            lookup=True,
        )
        assert response is None or isinstance(response, FragranceProfile)
        return response

    async def similar(
        self, profile: FragranceProfile, *, limit: int = 10
    ) -> tuple[FragranceProfile, ...]:
        def parse(body: dict) -> tuple[FragranceProfile, ...]:
            target = body.get("target")
            if not isinstance(target, dict):
                raise TypeError("invalid similar target")
            if target.get("id") != profile.id:
                return ()
            return _results(body, nested=True)

        params = {
            "perfume": profile.name,
            "house": profile.house,
            "limit": str(max(1, min(15, limit))),
            "format": "detailed",
        }
        response = await self._get("similar", params, parse, cache_identity=profile.id)
        assert isinstance(response, tuple)
        return response

    async def _get(
        self,
        path: str,
        params: dict[str, str],
        parse: Callable[[dict], _Result],
        *,
        lookup: bool = False,
        cache_identity: str = "",
    ) -> _Result:
        # Similarity responses depend on the expected target ID as well as the
        # outbound name/house. Include it in the cache key without sending it.
        key = (path, tuple(sorted((*params.items(), ("expected_id", cache_identity)))))
        entry = self._cache.get(key)
        if entry is not None:
            expiry, value = entry
            if _now() < expiry:
                self._cache.move_to_end(key)
                _log.debug("tenml_cache_hit")
                return value
            del self._cache[key]

        flight = self._flights.get(key)
        if flight is None:
            flight = _Flight(
                asyncio.create_task(self._load(key, path, params, parse, lookup))
            )
            self._flights[key] = flight
        flight.waiters += 1
        try:
            async with asyncio.timeout(_OPERATION_TIMEOUT):
                return await asyncio.shield(flight.task)
        except Exception as error:  # noqa: BLE001 - sanitized provider error
            raise to_upstream(error, FragranceCatalogUnavailable) from None
        finally:
            flight.waiters -= 1
            if flight.waiters == 0:
                if self._flights.get(key) is flight:
                    del self._flights[key]
                if not flight.task.done():
                    flight.task.cancel()
                await asyncio.gather(flight.task, return_exceptions=True)

    async def _load(
        self,
        key: _Key,
        path: str,
        params: dict[str, str],
        parse: Callable[[dict], _Result],
        lookup: bool,
    ) -> _Result:
        deadline = _now() + _OPERATION_TIMEOUT
        jitter = wait_exponential_jitter(multiplier=0.5, max=2)

        def retry_delay(state: RetryCallState) -> float:
            delay = float(jitter(state))
            error = state.outcome.exception() if state.outcome else None
            if isinstance(error, _Transient) and error.retry_after is not None:
                delay = max(delay, error.retry_after)
            if delay + _ATTEMPT_TIMEOUT > deadline - _now():
                raise FragranceCatalogUnavailable()
            return delay

        retrying = AsyncRetrying(
            retry=retry_if_exception_type(
                (
                    httpx.NetworkError,
                    httpx.TimeoutException,
                    httpx.RemoteProtocolError,
                    TimeoutError,
                    _Transient,
                )
            ),
            stop=stop_after_attempt(2),
            wait=retry_delay,
            sleep=_pause,
            reraise=True,
        )
        async with asyncio.timeout(_OPERATION_TIMEOUT):
            response = await retrying(self._attempt, path, params, deadline)
            if response.status_code == 404 and lookup:
                value = None
            elif response.status_code in {200, 400}:
                body = response.json()
                if not isinstance(body, dict):
                    raise TypeError("invalid response")
                if response.status_code == 400 and _uncovered(body):
                    value = None if lookup else ()
                elif response.status_code == 200:
                    value = parse(body)
                else:
                    raise ValueError("unexpected status")
            else:
                raise ValueError("unexpected status")
        ttl = _ttl(response.headers)
        if ttl:
            self._cache[key] = (_now() + ttl, value)
            self._cache.move_to_end(key)
            while len(self._cache) > _MAX_CACHE_ENTRIES:
                self._cache.popitem(last=False)
        return value

    async def _attempt(
        self, path: str, params: dict[str, str], deadline: float
    ) -> httpx.Response:
        while True:
            delay = max(0.0, self._cooldown_until - _now())
            if delay + _ATTEMPT_TIMEOUT > deadline - _now():
                raise FragranceCatalogUnavailable()
            if delay:
                await _pause(delay)
                continue
            async with self._slots:
                if self._cooldown_until > _now():
                    continue
                if _ATTEMPT_TIMEOUT > deadline - _now():
                    raise FragranceCatalogUnavailable()
                started = _now()
                try:
                    async with asyncio.timeout(_ATTEMPT_TIMEOUT):
                        response = await self._client.get(
                            f"{self._url}/{path}",
                            params=params,
                            timeout=_ATTEMPT_TIMEOUT,
                            follow_redirects=False,
                        )
                except Exception:
                    _log.debug(
                        "tenml_request",
                        status=None,
                        latency_ms=round((_now() - started) * 1000),
                    )
                    raise
                status = response.status_code
                _log.debug(
                    "tenml_request",
                    status=status,
                    latency_ms=round((_now() - started) * 1000),
                )
                if status in _TRANSIENT:
                    retry_after = (
                        _retry_after(response.headers.get("Retry-After"))
                        if status in {429, 503}
                        else None
                    )
                    if retry_after is not None:
                        self._cooldown_until = max(
                            self._cooldown_until, _now() + retry_after
                        )
                    raise _Transient(status, retry_after)
                return response
