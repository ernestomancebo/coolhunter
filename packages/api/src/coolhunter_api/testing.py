"""Seeded in-memory fakes for every port. Faker is only used by helpers that receive it."""

import asyncio
import hashlib
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from coolhunter_api.application.cache_keys import crop_hash
from coolhunter_api.application.ports import (
    MAX_STORED_MESSAGES,
    AgentReply,
    ConversationState,
    Described,
    Finding,
    FoundGarment,
    Vector,
)
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.garment import Association, Garment, PersonGarment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.photo import Box, Person, Photo
from coolhunter_api.platform.errors import (
    AppError,
    DescriberFailed,
    SearchFailed,
    ThumbnailRejected,
    UpstreamError,
)


class Faker(Protocol):
    """The slice of faker.Faker the helpers call; keeps faker out of this module."""

    random: Any

    def random_int(self, min: int = 0, max: int = 9999, step: int = 1) -> int: ...

    def random_element(self, elements: Sequence[str]) -> str: ...

    def binary(self, length: int) -> bytes: ...

    def pystr(self, min_chars: int | None = None, max_chars: int = 20) -> str: ...

    def sentence(self, nb_words: int = 6) -> str: ...

    def company(self) -> str: ...


Visibility = Literal["clear", "partial", "unclear"]
RRF_K = 60
THUMBNAIL_HOSTS = (
    "encrypted-tbn0.gstatic.com",
    "encrypted-tbn1.gstatic.com",
    "encrypted-tbn2.gstatic.com",
    "encrypted-tbn3.gstatic.com",
    "serpapi.com",
)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


class InMemoryCache:
    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self._items: dict[str, tuple[str, datetime]] = {}
        self.sets: list[tuple[str, str, int]] = []
        self.gets: list[str] = []

    async def get(self, key: str) -> str | None:
        self.gets.append(key)
        item = self._items.get(key)
        if item is None or self._clock.now() >= item[1]:
            return None
        return item[0]

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self.sets.append((key, value, ttl_seconds))
        expires = self._clock.now() + timedelta(seconds=ttl_seconds)
        self._items[key] = (value, expires)


class InMemoryQuotaStore:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.used: dict[str, int] = {}
        self.calls: list[tuple[str, int, int]] = []

    async def reserve(self, period: str, wanted: int, limit: int) -> int:
        async with self._lock:
            self.calls.append((period, wanted, limit))
            used = self.used.get(period, 0)
            granted = max(min(wanted, limit - used), 0)
            self.used[period] = used + granted
            return granted


def _utc(moment: datetime) -> datetime:
    """Aware UTC, the way the SQLite store returns times (naive means UTC)."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


class InMemoryConversationStore:
    """Same behaviour as SqliteConversationStore, in a dict."""

    def __init__(self) -> None:
        self._head: dict[str, tuple[int, datetime]] = {}
        self._garments: dict[str, dict[int, StoredGarment]] = {}
        self._listings: dict[str, dict[str, tuple[int | None, StoredListing]]] = {}
        self._messages: dict[str, list[ChatMessage]] = {}
        self._corrections: dict[str, list[Correction]] = {}
        self._budgets: dict[str, Budget] = {}

    async def start(self) -> None:
        pass

    async def close(self) -> None:
        pass

    def _touch(self, key: str, at: datetime, session: int | None = None) -> int:
        at = _utc(at)
        old_session, old_at = self._head.get(key, (0, at))
        number = old_session if session is None else session
        self._head[key] = (number, max(old_at, at))
        return number

    @staticmethod
    def _unique(ids: Sequence[object]) -> None:
        if len(set(ids)) != len(ids):
            raise UpstreamError("")

    async def load(
        self, conversation_key: str, message_limit: int = 20
    ) -> ConversationState | None:
        key = conversation_key
        if key not in self._head:
            return None
        session, updated_at = self._head[key]
        messages = self._messages.get(key, [])
        return ConversationState(
            session=session,
            garments=tuple(
                sorted(self._garments.get(key, {}).values(), key=lambda g: g.id)
            ),
            listings={i: row for i, (_, row) in self._listings.get(key, {}).items()},
            messages=tuple(messages[max(len(messages) - max(message_limit, 0), 0) :]),
            corrections=tuple(self._corrections.get(key, [])),
            budget=self._budgets.get(key),
            updated_at=updated_at,
        )

    async def start_session(
        self,
        conversation_key: str,
        garments: Sequence[StoredGarment],
        listings: Sequence[StoredListing],
        at: datetime,
    ) -> None:
        key = conversation_key
        self._unique([g.id for g in garments])
        self._unique([x.id for x in listings])
        owner = {i: g.id for g in garments for i in g.listing_ids}
        self._touch(key, at, self._head.get(key, (0, at))[0] + 1)
        self._garments[key] = {g.id: g for g in garments}
        self._listings[key] = {x.id: (owner.get(x.id), x) for x in listings}
        self._corrections.pop(key, None)
        self._budgets.pop(key, None)

    async def append_message(self, conversation_key: str, message: ChatMessage) -> None:
        message = message.model_copy(update={"at": _utc(message.at)})
        self._touch(conversation_key, message.at)
        kept = self._messages.setdefault(conversation_key, [])
        kept.append(message)
        del kept[: max(len(kept) - MAX_STORED_MESSAGES, 0)]

    async def save_listings(
        self,
        conversation_key: str,
        garment_id: int,
        listings: Sequence[StoredListing],
        status: Literal["found", "not_found", "refused"],
        at: datetime,
    ) -> None:
        key = conversation_key
        rows = self._listings.setdefault(key, {})
        kept = {i for i, (owner, _) in rows.items() if owner != garment_id}
        self._unique([x.id for x in listings])
        if kept & {x.id for x in listings}:
            raise UpstreamError("")
        self._touch(key, at)
        for i in [i for i in rows if i not in kept]:
            del rows[i]
        for x in listings:
            rows[x.id] = (garment_id, x)
        garment = self._garments.get(key, {}).get(garment_id)
        if garment is not None:
            self._garments[key][garment_id] = garment.model_copy(
                update={"status": status, "listing_ids": tuple(x.id for x in listings)}
            )

    async def set_budget(
        self, conversation_key: str, budget: Budget, at: datetime
    ) -> None:
        self._touch(conversation_key, at)
        self._budgets[conversation_key] = budget

    async def add_correction(
        self, conversation_key: str, correction: Correction
    ) -> None:
        correction = correction.model_copy(update={"at": _utc(correction.at)})
        self._touch(conversation_key, correction.at)
        self._corrections.setdefault(conversation_key, []).append(correction)

    def _drop(self, key: str) -> None:
        for table in (
            self._head,
            self._garments,
            self._listings,
            self._messages,
            self._corrections,
            self._budgets,
        ):
            table.pop(key, None)

    async def forget(self, conversation_key: str) -> None:
        self._drop(conversation_key)

    async def purge(self, older_than: datetime) -> int:
        cutoff = _utc(older_than)
        stale = [k for k, (_, at) in self._head.items() if at < cutoff]
        for key in stale:
            self._drop(key)
        return len(stale)


class ChatCall:
    """One ScriptedChatAgent.reply call, as it was made."""

    def __init__(
        self,
        state: ConversationState | None,
        new_text: str | None,
        event: Literal["photo", "text"],
        tools: Any,
    ) -> None:
        self.state = state
        self.new_text = new_text
        self.event = event
        self.tools = tools


class ScriptedChatAgent:
    """Answers with preset replies in order (the last one repeats), or raises `error`."""

    def __init__(
        self,
        replies: Sequence[AgentReply] = (),
        error: Exception | None = None,
    ) -> None:
        self._replies = list(replies) or [AgentReply(text="ok")]
        self._error = error
        self.calls: list[ChatCall] = []

    async def reply(
        self,
        *,
        state: ConversationState | None,
        new_text: str | None,
        event: Literal["photo", "text"],
        tools: Any,
    ) -> AgentReply:
        self.calls.append(ChatCall(state, new_text, event, tools))
        if self._error is not None:
            raise self._error
        index = min(len(self.calls), len(self._replies)) - 1
        return self._replies[index]


class InMemoryCropStore:
    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self._items: dict[str, tuple[bytes, datetime]] = {}
        self._counter = 0
        self.ttls: list[int] = []

    async def put(self, crop: bytes, ttl_seconds: int) -> str:
        self._counter += 1
        ref = f"crop-{self._counter}"
        expires = self._clock.now() + timedelta(seconds=ttl_seconds)
        self._items[ref] = (crop, expires)
        self.ttls.append(ttl_seconds)
        return ref

    async def get(self, ref: str) -> bytes | None:
        item = self._items.get(ref)
        if item is None or self._clock.now() >= item[1]:
            return None
        return item[0]


class FakeGarmentFinder:
    version = "fake-finder"

    def __init__(
        self, finding: Finding | None = None, error: AppError | None = None
    ) -> None:
        self._finding = finding or Finding(people=(), garments=(), notes=())
        self._error = error
        self.calls: list[Photo] = []

    async def find(self, photo: Photo) -> Finding:
        self.calls.append(photo)
        if self._error is not None:
            raise self._error
        return self._finding


class FakeDescriber:
    model_id = "fake-vlm"

    def __init__(
        self,
        texts: Mapping[str, str] | None = None,
        default: str = "red cotton t-shirt",
        fail_for: set[str] | None = None,
        visibility: Mapping[str, Visibility] | None = None,
    ) -> None:
        self._visibility = dict(visibility or {})
        self._texts = dict(texts or {})
        self._default = default
        self._fail_for = set(fail_for or ())
        self.calls: list[tuple[str, str | None]] = []

    async def describe(
        self, crop: bytes, max_chars: int, class_hint: str | None
    ) -> Described:
        digest = crop_hash(crop)
        self.calls.append((digest, class_hint))
        if digest in self._fail_for:
            raise DescriberFailed("fake describer failure")
        return Described(
            text=self._texts.get(digest, self._default),
            visibility=self._visibility.get(digest, "clear"),
        )


class FakePersonCropper:
    """Stands for the person crop: distinct bytes per photo and box, never the photo's own."""

    def __init__(self) -> None:
        self.calls: list[Box] = []

    @staticmethod
    def bytes_for(photo: Photo, box: Box) -> bytes:
        digest = hashlib.sha256(photo.content + box.model_dump_json().encode())
        return b"person-crop:" + digest.hexdigest().encode()

    async def crop(self, photo: Photo, box: Box) -> bytes:
        self.calls.append(box)
        return self.bytes_for(photo, box)


class FakePersonDescriber:
    """Lists garments per person crop hash; `fail_for` hashes raise DescriberFailed."""

    model_id = "fake-person-vlm"

    def __init__(
        self,
        garments: Mapping[str, Sequence[PersonGarment]] | None = None,
        default: Sequence[PersonGarment] = (),
        fail_for: set[str] | None = None,
    ) -> None:
        self._garments = {k: tuple(v) for k, v in (garments or {}).items()}
        self._default = tuple(default)
        self._fail_for = set(fail_for or ())
        self.calls: list[tuple[str, int]] = []

    async def describe(
        self, person_crop: bytes, max_chars: int
    ) -> tuple[PersonGarment, ...]:
        digest = crop_hash(person_crop)
        self.calls.append((digest, max_chars))
        if digest in self._fail_for:
            raise DescriberFailed("fake person describer failure")
        return self._garments.get(digest, self._default)


class FakeShoppingSearch:
    engine = "google_shopping"

    def __init__(
        self,
        listings_by_query: Mapping[str, tuple[Listing, ...]] | None = None,
        default: tuple[Listing, ...] = (),
        fail_for: set[str] | None = None,
    ) -> None:
        self._by_query = dict(listings_by_query or {})
        self._default = default
        self._fail_for = set(fail_for or ())
        self.calls: list[tuple[str, str, str]] = []

    async def search(self, query: str, gl: str, hl: str) -> tuple[Listing, ...]:
        self.calls.append((query, gl, hl))
        if query in self._fail_for:
            raise SearchFailed("fake search failure")
        return self._by_query.get(query, self._default)


class FakeThumbnailFetcher:
    def __init__(
        self, images: Mapping[str, bytes], reject: set[str] | None = None
    ) -> None:
        self._images = dict(images)
        self._reject = set(reject or ())
        self.calls: list[str] = []

    async def fetch(self, url: str) -> bytes:
        self.calls.append(url)
        if url in self._reject or url not in self._images:
            raise ThumbnailRejected("fake thumbnail rejected")
        return self._images[url]


class FakeEmbedder:
    def __init__(self, name: str = "fake", revision: str = "r0", dim: int = 8) -> None:
        self.name = name
        self.revision = revision
        self.dim = dim
        self.batches = 0
        self.images = 0

    def _vector(self, image: bytes) -> Vector:
        stream = b""
        block = hashlib.sha256(image).digest()
        while len(stream) < self.dim:
            stream += block
            block = hashlib.sha256(block).digest()
        raw = [stream[i] - 127.5 for i in range(self.dim)]
        norm = math.sqrt(sum(x * x for x in raw))
        return tuple(x / norm for x in raw)

    async def embed(self, images: Sequence[bytes]) -> tuple[Vector, ...]:
        self.batches += 1
        self.images += len(images)
        return tuple(self._vector(image) for image in images)


def _cosine(a: Vector, b: Vector) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norms = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norms if norms else 0.0


class FakeRefiner:
    async def rank(
        self,
        crop: Mapping[str, Vector],
        candidates: Sequence[tuple[Listing, Mapping[str, Vector]]],
        top_n: int,
    ) -> tuple[Match, ...]:
        scores = [0.0] * len(candidates)
        for name, query in crop.items():
            sims = [
                (_cosine(query, vectors[name]), candidates[i][0].position, i)
                for i, (_, vectors) in enumerate(candidates)
                if name in vectors
            ]
            sims.sort(key=lambda item: (-item[0], item[1]))
            for rank, (_, _, index) in enumerate(sims, start=1):
                scores[index] += 1 / (RRF_K + rank)
        order = sorted(
            range(len(candidates)),
            key=lambda i: (-scores[i], candidates[i][0].position),
        )[: max(top_n, 0)]
        return tuple(
            Match(listing=candidates[i][0], score=scores[i], rank=rank)
            for rank, i in enumerate(order, start=1)
        )


def fake_box(fake: Faker, width: int, height: int) -> Box:
    x1 = fake.random_int(0, max(width // 2 - 1, 0))
    y1 = fake.random_int(0, max(height // 2 - 1, 0))
    x2 = fake.random_int(x1 + 1, width)
    y2 = fake.random_int(y1 + 1, height)
    return Box(x1=x1, y1=y1, x2=x2, y2=y2)


def fake_person(fake: Faker, index: int, width: int, height: int) -> Person:
    return Person(
        index=index,
        box=fake_box(fake, width, height),
        score=round(fake.random.uniform(0.5, 1.0), 3),
    )


def fake_photo(fake: Faker) -> Photo:
    return Photo(
        content=fake.binary(128),
        media_type="image/jpeg",
        width=fake.random_int(200, 1200),
        height=fake.random_int(200, 1200),
    )


def fake_garment(
    fake: Faker,
    id: str,
    person: int | None = None,
    score: float | None = None,
    class_name: str | None = None,
) -> Garment:
    association = (
        Association(status="unknown", person=None, share=0.0, reason="no overlap")
        if person is None
        else Association(status="assigned", person=person, share=1.0, reason="inside")
    )
    return Garment(
        id=id,
        class_name=class_name or fake.random_element(["shirt", "pants", "dress"]),
        score=score if score is not None else round(fake.random.uniform(0.5, 1.0), 3),
        box=fake_box(fake, 640, 480),
        polygon=((0.0, 0.0), (10.0, 0.0), (10.0, 10.0)),
        region=fake.random_element(["upper", "lower", "full"]),
        association=association,
    )


def fake_finding(
    fake: Faker,
    people: int = 2,
    garments_per_person: int = 3,
    unassigned: int = 1,
) -> Finding:
    persons = tuple(fake_person(fake, i, 640, 480) for i in range(people))
    garments: list[FoundGarment] = []
    for person in range(people):
        for _ in range(garments_per_person):
            garment = fake_garment(fake, str(len(garments)), person=person)
            garments.append(FoundGarment(garment=garment, crop=fake.binary(64)))
    for _ in range(unassigned):
        garment = fake_garment(fake, str(len(garments)))
        garments.append(FoundGarment(garment=garment, crop=fake.binary(64)))
    return Finding(people=persons, garments=tuple(garments), notes=())


def fake_listing(fake: Faker, position: int) -> Listing:
    host = fake.random_element(THUMBNAIL_HOSTS)
    token = fake.pystr(min_chars=12, max_chars=12)
    return Listing(
        title=fake.sentence(nb_words=4),
        price=Decimal(fake.random_int(500, 20000)) / 100,
        currency="USD",
        merchant=fake.company(),
        thumbnail_url=f"https://{host}/images?q={token}",
        link=f"https://shop.example/{token}",
        position=position,
    )
