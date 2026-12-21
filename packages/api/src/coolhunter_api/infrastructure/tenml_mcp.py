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
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, cast, get_args
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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
    FragranceCloseness,
    FragranceComparison,
    FragranceGender,
    FragranceLookup,
    FragranceOccasion,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
    FragranceSeason,
    FragranceSteer,
    FragranceStyle,
    NotePyramid,
    is_provider_id,
    matches_fragrance,
    matches_identity,
    names_concentration,
)
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)

DEFAULT_URL = "https://mcp.10ml.com/mcp"
_ATTEMPT_TIMEOUT = 2.0
_OPERATION_TIMEOUT = 8.0
_ATTEMPTS = 3
_COOLDOWN = 30.0
_CACHE_TTL = 300.0
_MAX_CACHE_ENTRIES = 2000
_MAX_IN_FLIGHT = 3
_SEARCH_LIMIT = 15  # the provider allows 20 here; the port keeps one ceiling
_RECOMMEND_LIMIT = 15
_SIMILAR_LIMIT = 15
_ALTERNATIVES_LIMIT = 10
_TRANSIENT = frozenset({408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})
_NOT_COVERED = "not covered by the 10ML Fragrance Index"
_REJECTED = "input validation"
_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
_AUDIENCES = frozenset({"men", "women", "unisex"})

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


def _limit(value: int, maximum: int) -> int:
    return max(1, min(maximum, value))


def _reject() -> FragranceQueryRejected:
    # the input is never echoed: it may be a person's own words
    return FragranceQueryRejected()


def _short(value: str | None, longest: int) -> str | None:
    text = _text(value)
    if text is not None and len(text) > longest:
        raise _reject()
    return text


def _few(values: Sequence[str], most: int, longest: int) -> list[str] | None:
    """The cleaned items. Too many, or one too long, is rejected, never trimmed."""
    items = _texts(values)
    if items is None:
        return None
    if len(items) > most or any(len(item) > longest for item in items):
        raise _reject()
    return items


def _enum[T: str](value: T | None, allowed: Any) -> T | None:
    if value is None:
        return None
    if value not in get_args(allowed):
        raise _reject()
    return value


def _styles(values: Sequence[str]) -> list[str] | None:
    items = _few(values, 4, 20)
    return (
        None
        if items is None
        else [cast(str, _enum(item, FragranceStyle)) for item in items]
    )


def _id(value: str) -> str:
    text = value.strip()
    if not is_provider_id(text):
        raise _reject()
    return text


def _asked(ref: FragranceRef) -> str:
    """What to ask get_perfume: the provider id, else the name with its concentration."""
    if ref.provider_id is not None:
        return _id(ref.provider_id)
    name = (ref.name or "").strip()
    concentration = _text(ref.concentration)
    if concentration and not names_concentration(name):
        name = f"{name} {CONCENTRATIONS.get(concentration.upper(), concentration)}"
    return _short(name, 120) or ""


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
        if _REJECTED in said.casefold():
            raise FragranceQueryRejected()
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
    """The provider's "try" link on 10ml.com, keeping `q` and dropping utm_* tracking."""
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
                and host == "10ml.com"
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
            ):
                kept = [
                    (key, value)
                    for key, value in parse_qsl(parsed.query)
                    if not key.startswith("utm_")
                ]
                return urlunsplit(
                    (parsed.scheme, parsed.netloc, parsed.path, urlencode(kept), "")
                )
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


def _recognised(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    names = (item.get("id") if isinstance(item, dict) else item for item in value)
    return tuple(name for name in names if isinstance(name, str))


def _page(body: dict[str, Any], key: str, *, nested: bool) -> FragrancePage:
    items = body.get(key)
    if not isinstance(items, list):
        raise TypeError("invalid results")
    total = body.get("total")
    cursor = body.get("next_cursor")
    taste = body.get("taste")
    taste = taste if isinstance(taste, dict) else {}
    likes = _recognised(taste.get("liked_perfumes"))
    avoided = _recognised(taste.get("avoided_notes"))
    message = body.get("message")
    return FragrancePage(
        recognised_likes=likes,
        recognised_avoided_notes=avoided,
        relaxed=body.get("relaxed") is True,
        generic=(
            key == "picks"
            and _text(message) is not None
            and not likes
            and not avoided
            and not _recognised(taste.get("liked_notes"))
        ),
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


def _comparison(body: dict[str, Any], asked: Sequence[str]) -> FragranceComparison:
    items = body.get("perfumes")
    if not isinstance(items, list):
        raise TypeError("invalid comparison")
    unique = body.get("unique_notes")
    differences = _strings(body.get("differences"))
    perfumes = tuple(
        _profile(
            item["perfume"] if isinstance(item, dict) and "perfume" in item else item
        )
        for item in items
    )
    if sorted(p.id for p in perfumes) != sorted(asked):
        # the provider resolved something other than what was asked for
        raise FragranceNotInIndex()
    return FragranceComparison(
        perfumes=perfumes,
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
    """Only a profile that is the very fragrance named is the answer.

    Suggestions of a `found: false` reply are never returned.
    """
    if body.get("found") is not True:
        return FragranceLookup(status="not_found", profile=None)
    profile = _profile(body.get("perfume"))
    if ref.provider_id is not None:
        found = matches_identity(profile, ref)
        return FragranceLookup(
            status="found" if found else "not_found", profile=profile if found else None
        )
    if _text(ref.concentration) is not None or names_concentration(ref.name or ""):
        if matches_identity(profile, ref):
            return FragranceLookup(status="found", profile=profile)
        if matches_fragrance(profile, ref):
            # the fragrance exists, in another concentration than the one asked for
            return FragranceLookup(status="other_version", profile=profile)
        return FragranceLookup(status="not_found", profile=None)
    # a bare name: the provider picked a concentration unless it lists no other version
    if not matches_fragrance(profile, ref):
        return FragranceLookup(status="not_found", profile=None)
    if profile.concentration is None and matches_identity(profile, ref):
        return FragranceLookup(status="found", profile=profile)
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
        gender: FragranceGender | None = None,
        season: FragranceSeason | None = None,
        occasion: FragranceOccasion | None = None,
        styles: Sequence[FragranceStyle] = (),
        family: str | None = None,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        """Personalised picks. `likes` and `dislikes` must be provider ids.

        A bare name is silently resolved to one concentration, so saved
        favourites are resolved with `get()` first, one call each.
        """
        arguments = _arguments(
            likes=_few(likes, 6, 120),
            dislikes=_few(dislikes, 6, 120),
            liked_notes=_few(liked_notes, 8, 60),
            avoided_notes=_few(avoided_notes, 8, 60),
            gender=_enum(gender, FragranceGender),
            season=_enum(season, FragranceSeason),
            occasion=_enum(occasion, FragranceOccasion),
            style=_styles(styles),
            family=_short(family, 40),
            limit=_limit(limit, _RECOMMEND_LIMIT),
            cursor=_short(cursor, 64),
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
        gender: FragranceGender | None = None,
        season: FragranceSeason | None = None,
        occasion: FragranceOccasion | None = None,
        style: FragranceStyle | None = None,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        arguments = _arguments(
            query=_short(query, 200),
            house=_short(house, 80),
            notes_include=_few(notes_include, 8, 60),
            notes_exclude=_few(notes_exclude, 8, 60),
            accords=_few(accords, 6, 40),
            family=_short(family, 40),
            gender=_enum(gender, FragranceGender),
            season=_enum(season, FragranceSeason),
            occasion=_enum(occasion, FragranceOccasion),
            style=_enum(style, FragranceStyle),
            limit=_limit(limit, _SEARCH_LIMIT),
            cursor=_short(cursor, 64),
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
        steer: FragranceSteer | None = None,
        gender: FragranceGender | None = None,
        other_houses_only: bool = False,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage:
        provider_id = _id(provider_id)
        arguments = _arguments(
            perfume=provider_id,
            steer=_enum(steer, FragranceSteer),
            gender=_enum(gender, FragranceGender),
            other_houses_only=other_houses_only,
            limit=_limit(limit, _SIMILAR_LIMIT),
            cursor=_short(cursor, 64),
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
        closeness: FragranceCloseness | None = None,
        limit: int = 5,
    ) -> tuple[Alternative, ...]:
        provider_id = _id(provider_id)
        arguments = _arguments(
            perfume=provider_id,
            closeness=_enum(closeness, FragranceCloseness),
            limit=_limit(limit, _ALTERNATIVES_LIMIT),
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
            house=None if ref.provider_id is not None else _short(ref.house, 80),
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
        asked = [_id(item) for item in provider_ids]
        arguments = _arguments(perfumes=asked, response_format="detailed")
        return await self._run(
            "compare_perfumes",
            arguments,
            lambda body: _comparison(body, asked),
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
            except FragranceQueryRejected:
                span.set_attribute("status", "rejected")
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
        except (
            FragranceNotInIndex,
            FragranceQueryRejected,
            FragranceCatalogUnavailable,
        ):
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
