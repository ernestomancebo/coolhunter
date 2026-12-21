"""The FragranceDiscovery port backed by 10ML's MCP endpoint.

A thin stateless JSON-RPC client rather than the `mcp` SDK: each call is one POST
of `tools/call`, with no `initialize` and no session id. The provider reports tool
failures as HTTP 200 with `result.isError`, so that flag, not the status, decides.

Reliability mirrors the REST adapter: a 2 s attempt timeout inside an 8 s operation
deadline, bounded Tenacity retries with jitter, `Retry-After` honoured, a cooldown
after repeated 429s, a five-minute cache and at most three calls in flight.

Nothing here logs. The spans carry the tool, a count and a status: never a query,
a note, a name, an id or a URL.
"""

import asyncio
import json
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit

import httpx
import logfire
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.domain.fragrance import (
    CONCENTRATIONS,
    Alternative,
    FragranceComparison,
    FragranceLookup,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
    NotePyramid,
    matches_identity,
)
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
)

DEFAULT_URL = "https://mcp.10ml.com/mcp"
_ATTEMPT_TIMEOUT = 2.0
_OPERATION_TIMEOUT = 8.0
_ATTEMPTS = 3
_COOLDOWN = 30.0
_CACHE_TTL = 300.0
_MAX_CACHE_ENTRIES = 2000
_MAX_IN_FLIGHT = 3
_MAX_LIMIT = 15
_TRANSIENT = frozenset({408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})
_NOT_COVERED = "not covered by the 10ML Fragrance Index"
_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
_AUDIENCES = frozenset({"men", "women", "unisex"})
_CONCENTRATION_WORDS = re.compile(
    r"(?:^|\s)(?:extrait de parfum|eau de parfum|eau de toilette|eau de cologne"
    r"|extrait|parfum|edp|edt|edc)$"
)

type _Clock = Callable[[], float]
type _Sleep = Callable[[float], Awaitable[None]]


class _Transient(Exception):
    def __init__(self, status: int, retry_after: float | None = None):
        self.status = status
        self.retry_after = retry_after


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


# --- request building ---------------------------------------------------------


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _texts(values: Sequence[str] | None) -> list[str] | None:
    cleaned = [item.strip() for item in values or () if item and item.strip()]
    return cleaned or None


def _arguments(**values: Any) -> dict[str, Any]:
    """The arguments worth sending: no None, blank text, empty list or false flag."""
    wire: dict[str, Any] = {}
    for key, value in values.items():
        if isinstance(value, str):
            value = _text(value)
        elif isinstance(value, (list, tuple)):
            value = _texts(value)
        if value is None or value is False:
            continue
        wire[key] = value
    return wire


def _limit(value: int) -> int:
    return max(1, min(_MAX_LIMIT, value))


def _names_concentration(name: str) -> bool:
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", name.casefold()).split())
    return _CONCENTRATION_WORDS.search(folded) is not None


def _asked(ref: FragranceRef) -> str:
    """What to ask get_perfume: the provider id, else the name with its concentration."""
    if ref.provider_id:
        return ref.provider_id.strip()
    name = ref.name.strip()
    concentration = _text(ref.concentration)
    if concentration and not _names_concentration(name):
        name = f"{name} {CONCENTRATIONS.get(concentration.upper(), concentration)}"
    return name


# --- response decoding --------------------------------------------------------


def _payload(response: httpx.Response) -> Mapping[str, Any]:
    """The JSON-RPC message, from a JSON body or the last data line of an event stream."""
    if "text/event-stream" in response.headers.get("content-type", "").lower():
        message: Any = None
        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    candidate = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(candidate, dict) and (
                    "result" in candidate or "error" in candidate
                ):
                    message = candidate
        body = message
    else:
        body = response.json()
    if not isinstance(body, dict):
        raise TypeError("invalid response")
    return body


def _structured(response: httpx.Response) -> dict[str, Any]:
    body = _payload(response)
    if body.get("error") is not None:
        raise FragranceCatalogUnavailable()
    result = body.get("result")
    if not isinstance(result, dict):
        raise TypeError("invalid result")
    said = " ".join(
        part["text"]
        for part in result.get("content") or ()
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    )
    if result.get("isError"):
        # the sentence is the provider's and may echo the request: never kept
        if _NOT_COVERED in said:
            raise FragranceNotInIndex()
        raise FragranceCatalogUnavailable()
    content = result.get("structuredContent")
    if not isinstance(content, dict):
        content = json.loads(said)
    if not isinstance(content, dict):
        raise TypeError("invalid content")
    return content


# --- parsing ------------------------------------------------------------------


def _strings(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(item for item in value if isinstance(item, str))


def _score(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5:
        return value
    return None


def _source_url(links: Any) -> str | None:
    """The provider's "try" link on 10ml.com, without its query string."""
    if not isinstance(links, list):
        return None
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
                return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        except ValueError:
            continue
    return None


def _pyramid(value: Any) -> NotePyramid | None:
    if not isinstance(value, dict):
        return None
    return NotePyramid(
        top=_strings(value.get("top")),
        heart=_strings(value.get("heart")),
        base=_strings(value.get("base")),
    )


def _profile(item: Any) -> FragranceProfile:
    if not isinstance(item, dict):
        raise TypeError("invalid fragrance")
    identity = {key: _text(item.get(key)) for key in ("id", "house", "name")}
    if None in identity.values():
        raise ValueError("missing identity")
    year = item.get("year")
    gender = item.get("gender")
    return FragranceProfile(
        id=cast(str, identity["id"]),
        house=cast(str, identity["house"]),
        name=cast(str, identity["name"]),
        concentration=_text(item.get("concentration")),
        family=_text(item.get("family")),
        accords=_strings(item.get("accords")),
        key_notes=_strings(item.get("key_notes")),
        pyramid=_pyramid(item.get("pyramid")),
        occasions=_strings(item.get("occasions")),
        projection=_score(item.get("projection")),
        longevity=_score(item.get("longevity")),
        character=_text(item.get("character")),
        source_url=_source_url(item.get("links")),
        year=year if isinstance(year, int) and not isinstance(year, bool) else None,
        audience=gender if gender in _AUDIENCES else None,
        seasons=_strings(item.get("seasons")),
        styles=_strings(item.get("styles")),
        other_versions=_strings(item.get("other_versions")),
    )


def _page(body: dict[str, Any], key: str, *, nested: bool) -> FragrancePage:
    items = body.get(key)
    if not isinstance(items, list):
        raise TypeError("invalid results")
    total = body.get("total")
    cursor = body.get("next_cursor")
    return FragrancePage(
        items=tuple(_profile(item["perfume"] if nested else item) for item in items),
        next_cursor=cursor if isinstance(cursor, str) and cursor else None,
        total=total if isinstance(total, int) and not isinstance(total, bool) else None,
    )


def _alternatives(body: dict[str, Any], provider_id: str) -> tuple[Alternative, ...]:
    original = body.get("original")
    if isinstance(original, dict) and original.get("id") not in (None, provider_id):
        return ()
    items = body.get("alternatives")
    if not isinstance(items, list):
        raise TypeError("invalid alternatives")
    found = []
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("invalid alternative")
        identity = {key: _text(item.get(key)) for key in ("id", "name", "house")}
        if None in identity.values():
            raise ValueError("missing identity")
        found.append(
            Alternative(
                profile_id=cast(str, identity["id"]),
                name=cast(str, identity["name"]),
                house=cast(str, identity["house"]),
                closeness=_text(item.get("closeness")) or "",
                why=_text(item.get("why")) or "",
            )
        )
    return tuple(found)


def _comparison(body: dict[str, Any]) -> FragranceComparison:
    items = body.get("perfumes")
    if not isinstance(items, list):
        raise TypeError("invalid comparison")
    unique = body.get("unique_notes")
    differences = _strings(body.get("differences"))
    return FragranceComparison(
        perfumes=tuple(
            _profile(
                item["perfume"]
                if isinstance(item, dict) and "perfume" in item
                else item
            )
            for item in items
        ),
        shared_notes=_strings(body.get("shared_notes")) or (),
        unique_notes={
            str(key): _strings(value) or ()
            for key, value in (unique.items() if isinstance(unique, dict) else ())
        },
        shared_accords=_strings(body.get("shared_accords")) or (),
        differences=differences or (),
        closeness=_text(body.get("closeness")),
    )


def _lookup(body: dict[str, Any], ref: FragranceRef) -> FragranceLookup:
    """Only a profile that is the very fragrance named is returned; suggestions never are."""
    if body.get("found") is not True:
        # found: false carries unrelated suggestions, which are never the answer
        return FragranceLookup(status="not_found", profile=None)
    profile = _profile(body.get("perfume"))
    named = (
        ref.provider_id is not None
        or _text(ref.concentration) is not None
        or _names_concentration(ref.name)
    )
    if named or profile.concentration is None:
        found = matches_identity(profile, ref)
        return FragranceLookup(
            status="found" if found else "not_found", profile=profile if found else None
        )
    # a bare name: the provider picked a concentration unless it listed no other version
    same = matches_identity(
        profile, ref.model_copy(update={"concentration": profile.concentration})
    )
    if not same:
        return FragranceLookup(status="not_found", profile=None)
    status = "found" if profile.other_versions == () else "assumed_concentration"
    return FragranceLookup(status=status, profile=profile)


def _cache_key(tool: str, arguments: dict[str, Any]) -> str:
    return tool + json.dumps(arguments, sort_keys=True, separators=(",", ":"))


class TenMLDiscovery:
    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str = DEFAULT_URL,
        *,
        clock: _Clock = time.monotonic,
        sleep: _Sleep = asyncio.sleep,
    ) -> None:
        self._client = client
        self._url = str(url)
        self._clock = clock
        self._sleep = sleep
        self._slots = asyncio.Semaphore(_MAX_IN_FLIGHT)
        self._cooldown_until = 0.0
        self._ids = 0
        self._cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    def __repr__(self) -> str:
        return "TenMLDiscovery()"

    async def recommend(
        self,
        *,
        likes: Sequence[str] = (),
        dislikes: Sequence[str] = (),
        liked_notes: Sequence[str] = (),
        avoided_notes: Sequence[str] = (),
        gender: str | None = None,
        season: str | None = None,
        occasion: str | None = None,
        style: str | None = None,
        family: str | None = None,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        arguments = _arguments(
            likes=likes,
            dislikes=dislikes,
            liked_notes=liked_notes,
            avoided_notes=avoided_notes,
            gender=gender,
            season=season,
            occasion=occasion,
            style=style,
            family=family,
            limit=_limit(limit),
            cursor=cursor,
            response_format="detailed",
        )
        return await self._run(
            "recommend_perfumes",
            arguments,
            lambda body: _page(body, "picks", nested=True),
            lambda page: len(page.items),
        )

    async def search(
        self,
        *,
        query: str | None = None,
        house: str | None = None,
        notes_include: Sequence[str] = (),
        notes_exclude: Sequence[str] = (),
        accords: Sequence[str] = (),
        family: str | None = None,
        gender: str | None = None,
        season: str | None = None,
        occasion: str | None = None,
        style: str | None = None,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        arguments = _arguments(
            query=query,
            house=house,
            notes_include=notes_include,
            notes_exclude=notes_exclude,
            accords=accords,
            family=family,
            gender=gender,
            season=season,
            occasion=occasion,
            style=style,
            limit=_limit(limit),
            cursor=cursor,
            response_format="detailed",
        )
        return await self._run(
            "search_perfumes",
            arguments,
            lambda body: _page(body, "results", nested=False),
            lambda page: len(page.items),
        )

    async def similar(
        self,
        provider_id: str,
        *,
        steer: str | None = None,
        gender: str | None = None,
        other_houses_only: bool = False,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        arguments = _arguments(
            perfume=provider_id,
            steer=steer,
            gender=gender,
            other_houses_only=other_houses_only,
            limit=_limit(limit),
            cursor=cursor,
            response_format="detailed",
        )

        def parse(body: dict[str, Any]) -> FragrancePage:
            target = body.get("target")
            if isinstance(target, dict) and target.get("id") not in (None, provider_id):
                return FragrancePage(items=(), next_cursor=None, total=0)
            return _page(body, "results", nested=True)

        return await self._run(
            "find_similar_perfumes", arguments, parse, lambda page: len(page.items)
        )

    async def alternatives(
        self,
        provider_id: str,
        *,
        closeness: str | None = None,
        limit: int = 5,
    ) -> tuple[Alternative, ...]:
        arguments = _arguments(
            perfume=provider_id, closeness=closeness, limit=_limit(limit)
        )
        return await self._run(
            "find_perfume_alternatives",
            arguments,
            lambda body: _alternatives(body, provider_id),
            len,
        )

    async def get(self, ref: FragranceRef) -> FragranceLookup:
        arguments = _arguments(
            perfume=_asked(ref),
            house=None if ref.provider_id else ref.house,
            response_format="detailed",
        )
        return await self._run(
            "get_perfume",
            arguments,
            lambda body: _lookup(body, ref),
            lambda lookup: 0 if lookup.profile is None else 1,
        )

    async def compare(self, provider_ids: Sequence[str]) -> FragranceComparison:
        if not 2 <= len(provider_ids) <= 4:
            raise ValueError("compare takes 2 to 4 provider ids")
        arguments = _arguments(perfumes=list(provider_ids), response_format="detailed")
        return await self._run(
            "compare_perfumes",
            arguments,
            _comparison,
            lambda comparison: len(comparison.perfumes),
        )

    async def _run[T](
        self,
        tool: str,
        arguments: dict[str, Any],
        parse: Callable[[dict[str, Any]], T],
        counted: Callable[[T], int],
    ) -> T:
        with logfire.span("fragrance {tool}", tool=tool) as span:
            try:
                result = parse(await self._call(tool, arguments))
                count = counted(result)
            except FragranceNotInIndex:
                span.set_attribute("status", "not_in_index")
                raise
            except Exception:  # noqa: BLE001 - sanitized provider error
                # a reply that cannot be parsed must not be served again from cache
                self._cache.pop(_cache_key(tool, arguments), None)
                # nothing of the provider's text, ids or URLs travels with the error
                span.set_attribute("status", "unavailable")
                raise FragranceCatalogUnavailable() from None
            span.set_attribute("count", count)
            span.set_attribute("status", "ok")
            return result

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        key = _cache_key(tool, arguments)
        entry = self._cache.get(key)
        if entry is not None:
            expiry, body = entry
            if self._clock() < expiry:
                self._cache.move_to_end(key)
                return body
            del self._cache[key]
        try:
            async with asyncio.timeout(_OPERATION_TIMEOUT):
                response = await self._fetch(tool, arguments)
            body = _structured(response)
        except FragranceNotInIndex, FragranceCatalogUnavailable:
            raise
        except Exception:  # noqa: BLE001 - sanitized provider error
            raise FragranceCatalogUnavailable() from None
        self._cache[key] = (self._clock() + _CACHE_TTL, body)
        self._cache.move_to_end(key)
        while len(self._cache) > _MAX_CACHE_ENTRIES:
            self._cache.popitem(last=False)
        return body

    async def _fetch(self, tool: str, arguments: dict[str, Any]) -> httpx.Response:
        deadline = self._clock() + _OPERATION_TIMEOUT
        jitter = wait_exponential_jitter(multiplier=0.5, max=2)

        def retry_delay(state: RetryCallState) -> float:
            delay = float(jitter(state))
            error = state.outcome.exception() if state.outcome else None
            if isinstance(error, _Transient) and error.retry_after is not None:
                delay = max(delay, error.retry_after)
            if delay + _ATTEMPT_TIMEOUT > deadline - self._clock():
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
            stop=stop_after_attempt(_ATTEMPTS),
            wait=retry_delay,
            sleep=self._sleep,
            reraise=True,
        )
        try:
            return await retrying(self._attempt, tool, arguments, deadline)
        except _Transient as error:
            if error.status == 429:
                # repeated rate limiting: later calls fail fast until the cooldown ends
                self._cooldown_until = max(
                    self._cooldown_until, self._clock() + _COOLDOWN
                )
            raise FragranceCatalogUnavailable() from None

    async def _attempt(
        self, tool: str, arguments: dict[str, Any], deadline: float
    ) -> httpx.Response:
        while True:
            delay = max(0.0, self._cooldown_until - self._clock())
            if delay + _ATTEMPT_TIMEOUT > deadline - self._clock():
                raise FragranceCatalogUnavailable()
            if delay:
                await self._sleep(delay)
                continue
            async with self._slots:
                if self._cooldown_until > self._clock():
                    continue
                if _ATTEMPT_TIMEOUT > deadline - self._clock():
                    raise FragranceCatalogUnavailable()
                self._ids += 1
                async with asyncio.timeout(_ATTEMPT_TIMEOUT):
                    response = await self._client.post(
                        self._url,
                        json={
                            "jsonrpc": "2.0",
                            "id": self._ids,
                            "method": "tools/call",
                            "params": {"name": tool, "arguments": arguments},
                        },
                        headers=_HEADERS,
                        timeout=_ATTEMPT_TIMEOUT,
                        follow_redirects=False,
                    )
            status = response.status_code
            if status in _TRANSIENT:
                retry_after = (
                    _retry_after(response.headers.get("Retry-After"))
                    if status in {429, 503}
                    else None
                )
                if retry_after is not None:
                    self._cooldown_until = max(
                        self._cooldown_until, self._clock() + retry_after
                    )
                raise _Transient(status, retry_after)
            return response
