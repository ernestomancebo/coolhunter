"""Seeded in-memory fakes for every port. Faker is only used by helpers that receive it."""

import asyncio
import functools
import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from coolhunter_api.application.cache_keys import crop_hash
from coolhunter_api.application.conversation_key import user_key as key_of
from coolhunter_api.application.ports import (
    CLOSET_UPLOADS,
    MAX_STORED_MESSAGES,
    AgentReply,
    Claim,
    ClaimResult,
    ClosetSettings,
    ColourStudy,
    Conversation,
    ConversationMessage,
    ConversationRef,
    ConversationState,
    CutGarment,
    Described,
    Finding,
    FoundGarment,
    GarmentWords,
    HuntNotFound,
    Intent,
    IntentContext,
    StylistReply,
    Vector,
    cutout_folder,
    cutout_path,
    is_selfie_of,
    split_cutout_path,
    split_upload_path,
    upload_folder,
    upload_path,
)
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    Gone,
    ProductRef,
)
from coolhunter_api.domain.closet import COLOURS, GarmentColour, Kind, lab_of
from coolhunter_api.domain.closet import Garment as ClosetGarment
from coolhunter_api.domain.colour import RegionSamples
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.fragrance import (
    Alternative,
    FragranceComparison,
    FragranceLookup,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
)
from coolhunter_api.domain.garment import Association, Garment, PersonGarment
from coolhunter_api.domain.hunt import Hunt, opened
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.photo import Box, Person, Photo
from coolhunter_api.domain.profile import Profile
from coolhunter_api.platform.errors import (
    AppError,
    ClosetFull,
    ConversationNotFound,
    DailyLimitReached,
    DescriberFailed,
    GarmentNotFound,
    InvalidPhoto,
    PhotoMissing,
    PhotoTooLarge,
    SearchFailed,
    ThumbnailRejected,
    UpstreamError,
)

# The identities and the clock the tests share. A user key is made as production
# makes it (the HMAC of the sign-in id), so it is the 64 hex characters a real one is.
NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
OWNER, OTHER_OWNER = "user_2abc", "user_2bob"
TEST_SECRET = "test-user-key-secret"
USER = key_of(OWNER, TEST_SECRET)
OTHER_USER = key_of(OTHER_OWNER, TEST_SECRET)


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


def catalog_product(n: int, variants: tuple[str, ...] = ("v1",)) -> CatalogProduct:
    """The nth catalog product, with one available size M variant per name given."""
    pid = f"gid://shopify/p/test-{n}"
    return CatalogProduct(
        id=pid,
        title=f"Test jacket {n}",
        image_url=None,
        variants=tuple(
            CatalogVariant(
                id=f"{pid}-{v}",
                title="M",
                price=Decimal(10),
                currency="GBP",
                available=True,
                seller="Test shop",
                url="https://example.test/p",
                options={"Size": "M"},
            )
            for v in variants
        ),
    )


class FakeCatalog:
    """Answers searches with the given pages in order, then empty pages."""

    def __init__(
        self,
        pages: Sequence[CatalogPage] = (),
        known: Mapping[str, CatalogProduct] | None = None,
    ) -> None:
        self._pages = list(pages)
        self._known = dict(known or {})
        self.searches: list[tuple[str, CatalogFilters, str | None]] = []
        self.lookups: list[tuple[ProductRef, ...]] = []

    async def search(
        self, query: str, filters: CatalogFilters, cursor: str | None = None
    ) -> CatalogPage:
        self.searches.append((query, filters, cursor))
        if self._pages:
            return self._pages.pop(0)
        return CatalogPage(products=(), cursor=None)

    async def lookup(
        self, refs: Sequence[ProductRef], country: str
    ) -> tuple[CatalogProduct | Gone, ...]:
        self.lookups.append(tuple(refs))
        return tuple(self._known.get(ref.product_id) or Gone(ref=ref) for ref in refs)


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


# --- the shopper


class InMemoryProfileStore:
    def __init__(self) -> None:
        self._profiles: dict[str, Profile] = {}
        self.saves: list[tuple[str, Profile]] = []
        self._locks: dict[str, asyncio.Lock] = {}

    async def load(self, user_key: str) -> Profile:
        return self._profiles.get(user_key, Profile())

    async def mutate(
        self, user_key: str, change: Callable[[Profile], Profile]
    ) -> Profile:
        lock = self._locks.setdefault(user_key, asyncio.Lock())
        async with lock:
            current = self._profiles.get(user_key, Profile())
            profile = change(current)
            if profile != current:
                await self.save(user_key, profile)
            return profile

    async def save(self, user_key: str, profile: Profile) -> None:
        self.saves.append((user_key, profile))
        self._profiles[user_key] = profile

    async def forget(self, user_key: str) -> None:
        self._profiles.pop(user_key, None)


class InMemoryConversationHistory:
    """Ids are conversation-1, conversation-2, ... across all users, unless given."""

    def __init__(self) -> None:
        self._conversations: dict[str, tuple[str, Conversation]] = {}
        self._messages: dict[str, list[ConversationMessage]] = {}
        self._counter = 0

    def _owned(self, user_key: str, conversation_id: str) -> Conversation:
        owner, conversation = self._conversations.get(conversation_id, (None, None))
        if owner != user_key or conversation is None:
            raise ConversationNotFound("no such conversation")
        return conversation

    def _replace(
        self, user_key: str, conversation: Conversation, **changes: Any
    ) -> None:
        updated = Conversation.model_validate(conversation.model_dump() | changes)
        self._conversations[conversation.id] = (user_key, updated)

    async def list_conversations(self, user_key: str) -> tuple[Conversation, ...]:
        mine = [t for owner, t in self._conversations.values() if owner == user_key]
        return tuple(sorted(mine, key=lambda t: t.updated_at, reverse=True))

    async def get_conversation(
        self, user_key: str, conversation_id: str
    ) -> Conversation | None:
        try:
            return self._owned(user_key, conversation_id)
        except ConversationNotFound:
            return None

    async def create_conversation(
        self,
        user_key: str,
        at: datetime,
        title: str | None = None,
        conversation_id: str | None = None,
    ) -> Conversation:
        if conversation_id is not None and conversation_id in self._conversations:
            return self._owned(user_key, conversation_id)
        if conversation_id is None:
            self._counter += 1
            conversation_id = f"conversation-{self._counter}"
        conversation = Conversation(
            id=conversation_id, title=title, created_at=at, updated_at=at
        )
        self._conversations[conversation.id] = (user_key, conversation)
        self._messages[conversation.id] = []
        return conversation

    async def rename_conversation(
        self, user_key: str, conversation_id: str, title: str
    ) -> None:
        self._replace(user_key, self._owned(user_key, conversation_id), title=title)

    async def set_archived(
        self, user_key: str, conversation_id: str, archived: bool
    ) -> None:
        self._replace(
            user_key, self._owned(user_key, conversation_id), archived=archived
        )

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        if await self.get_conversation(user_key, conversation_id) is not None:
            del self._conversations[conversation_id]
            del self._messages[conversation_id]

    async def load_messages(
        self, user_key: str, conversation_id: str
    ) -> tuple[ConversationMessage, ...]:
        self._owned(user_key, conversation_id)
        return tuple(self._messages[conversation_id])

    async def append_message(
        self, user_key: str, conversation_id: str, message: ConversationMessage
    ) -> None:
        conversation = self._owned(user_key, conversation_id)
        kept = self._messages[conversation_id]
        index = next((i for i, m in enumerate(kept) if m.id == message.id), None)
        if index is None:
            kept.append(message)
        else:
            kept[index] = message
        updated_at = max(conversation.updated_at, message.created_at)
        self._replace(user_key, conversation, updated_at=updated_at)

    async def expired(self, older_than: datetime) -> tuple[ConversationRef, ...]:
        # dicts keep insertion order: creation order, as the SQL store's seq
        return tuple(
            ConversationRef(user_key=owner, conversation_id=t.id)
            for owner, t in self._conversations.values()
            if t.updated_at < older_than
        )

    async def forget(self, user_key: str) -> None:
        for conversation in await self.list_conversations(user_key):
            await self.delete_conversation(user_key, conversation.id)


class InMemoryColourStudyStore:
    def __init__(self) -> None:
        self._studies: dict[str, ColourStudy] = {}

    async def load(self, user_key: str) -> ColourStudy | None:
        return self._studies.get(user_key)

    async def save(self, user_key: str, study: ColourStudy) -> None:
        self._studies[user_key] = study

    async def clear(self, user_key: str) -> None:
        self._studies.pop(user_key, None)

    async def purge(self, older_than: datetime) -> int:
        idle = [k for k, s in self._studies.items() if s.updated_at < older_than]
        for user_key in idle:
            del self._studies[user_key]
        return len(idle)


@dataclass
class _ClosetRow:
    user_key: str
    garment: ClosetGarment
    queued_at: datetime | None = None
    claimed_at: datetime | None = None
    attempts: int = 0

    @property
    def waiting_since(self) -> datetime:
        return self.queued_at or self.garment.created_at


class InMemoryClosetStore:
    """No method awaits, so each one is atomic as the SQL transactions are."""

    def __init__(self) -> None:
        self._rows: dict[str, _ClosetRow] = {}
        self._settings: dict[str, ClosetSettings] = {}
        self._reserved: dict[str, tuple[date, int]] = {}
        # whose settings row "forget" left holding {}
        self._emptied: set[str] = set()

    def _owned(self, user_key: str, garment_id: str) -> _ClosetRow:
        row = self._rows.get(garment_id)
        if row is None or row.user_key != user_key:
            raise GarmentNotFound("no such garment")
        return row

    def _oldest_first(self) -> list[_ClosetRow]:
        return sorted(
            self._rows.values(),
            key=lambda row: (row.garment.created_at, row.garment.id),
        )

    async def reserve(
        self,
        user_key: str,
        garments: Sequence[ClosetGarment],
        today: date,
        *,
        daily: int,
        closet: int,
        replaces: str | None = None,
        carry: Callable[[ClosetGarment, ClosetGarment], ClosetGarment] | None = None,
    ) -> None:
        if carry is not None and replaces is None:
            raise ValueError("there is nothing to carry over without a retake")
        if replaces is not None:
            if len(garments) != 1:
                raise ValueError("a retake replaces one garment with one")
            old = self._owned(user_key, replaces).garment
            if carry is not None:
                carried = carry(old, garments[0])
                if carried.id != garments[0].id:
                    raise ValueError("carry must keep the new garment's id")
                garments = [carried]
        day, count = self._reserved.get(user_key, (today, 0))
        count = count if day == today else 0
        if count + len(garments) > daily:
            raise DailyLimitReached("no more photos today")
        held = sum(
            row.user_key == user_key and i != replaces for i, row in self._rows.items()
        )
        if held + len(garments) > closet:
            raise ClosetFull("the closet is full")
        ids = [garment.id for garment in garments]
        if len(set(ids)) < len(ids) or any(i in self._rows for i in ids):
            raise UpstreamError("")
        if replaces is not None:
            del self._rows[replaces]
        for garment in garments:
            self._rows[garment.id] = _ClosetRow(user_key, garment)
        self._reserved[user_key] = (today, count + len(garments))

    async def garments(self, user_key: str) -> tuple[ClosetGarment, ...]:
        return tuple(
            row.garment for row in self._oldest_first() if row.user_key == user_key
        )

    async def garment(self, user_key: str, garment_id: str) -> ClosetGarment:
        return self._owned(user_key, garment_id).garment

    async def mutate(
        self,
        user_key: str,
        changes: Mapping[str, Callable[[ClosetGarment], ClosetGarment]],
    ) -> tuple[ClosetGarment, ...]:
        rows = [self._owned(user_key, garment_id) for garment_id in changes]
        changed = tuple(
            change(row.garment) for row, change in zip(rows, changes.values())
        )
        for row, garment in zip(rows, changed):
            row.garment = garment
        return changed

    async def mark_queued(
        self,
        user_key: str,
        ids: Sequence[str],
        now: datetime,
        stuck_after: timedelta,
    ) -> tuple[str, ...]:
        rows = [self._owned(user_key, garment_id) for garment_id in dict.fromkeys(ids)]
        queued = []
        for row in rows:
            reading = row.garment.reading
            if reading == "reserved" or (
                reading == "queued" and row.waiting_since < now - stuck_after
            ):
                row.garment = row.garment.model_copy(update={"reading": "queued"})
                row.queued_at = now
                row.attempts = 0
                queued.append(row.garment.id)
        return tuple(queued)

    async def stuck(self, user_key: str, before: datetime) -> frozenset[str]:
        return frozenset(
            row.garment.id
            for row in self._rows.values()
            if row.user_key == user_key
            and row.garment.reading == "queued"
            and row.waiting_since < before
        )

    async def claim(
        self, garment_id: str, now: datetime, *, lease: timedelta, at_once: int
    ) -> ClaimResult:
        def taken(row: _ClosetRow) -> bool:
            return row.claimed_at is not None and row.claimed_at > now - lease

        row = self._rows.get(garment_id)
        if row is None or row.garment.reading != "queued":
            return "gone"
        if taken(row) or sum(map(taken, self._rows.values())) >= at_once:
            return "busy"
        row.claimed_at = now
        row.attempts += 1
        return Claim(user_key=row.user_key, garment=row.garment, attempt=row.attempts)

    async def release(self, garment_id: str) -> None:
        if row := self._rows.get(garment_id):
            row.claimed_at = None

    async def delete(self, user_key: str, garment_id: str) -> None:
        self._owned(user_key, garment_id)
        del self._rows[garment_id]

    async def settings(self, user_key: str) -> ClosetSettings:
        return self._settings.get(user_key, ClosetSettings())

    async def change_settings(
        self, user_key: str, change: Callable[[ClosetSettings], ClosetSettings]
    ) -> ClosetSettings:
        settings = change(await self.settings(user_key))
        self._settings[user_key] = settings
        return settings

    async def stale(self, before: datetime) -> tuple[tuple[str, ClosetGarment], ...]:
        return tuple(
            (row.user_key, row.garment)
            for row in self._oldest_first()
            if row.garment.reading in ("reserved", "queued")
            and row.waiting_since < before
        )

    async def existing(self, ids: Sequence[str]) -> frozenset[str]:
        return frozenset(i for i in ids if i in self._rows)

    async def forget(self, user_key: str) -> None:
        self._rows = {
            i: row for i, row in self._rows.items() if row.user_key != user_key
        }
        if user_key in self._settings or user_key in self._reserved:
            self._emptied.add(user_key)
        self._settings.pop(user_key, None)

    async def purge_settings(self, today: date) -> int:
        # SQL removes a row holding {}: one only a reservation made, or a forgotten
        # one. Changed settings are stored in full, defaults included.
        gone = [
            user_key
            for user_key in {*self._reserved, *self._emptied} - set(self._settings)
            if user_key not in self._reserved or self._reserved[user_key][0] < today
        ]
        for user_key in gone:
            self._emptied.discard(user_key)
            self._reserved.pop(user_key, None)
        return len(gone)


class InMemoryClosetFiles:
    """Pictures by path, as BlobClosetFiles keeps them. `photos` maps a path to
    (content, uploaded_at), `cutouts` to its content, saved at `cutout_times` or
    else NOW; set `delete_error` to make deletes fail."""

    def __init__(self, *, max_bytes: int = 10 * 1024 * 1024) -> None:
        self.photos: dict[str, tuple[bytes, datetime]] = {}
        self.cutouts: dict[str, bytes] = {}
        self.cutout_times: dict[str, datetime] = {}
        self.delete_error: Exception | None = None
        self._max_bytes = max_bytes

    def put_photo(
        self,
        user_key: str,
        garment_id: str,
        content: bytes,
        *,
        uploaded_at: datetime = NOW,
    ) -> None:
        """What the browser does with its signed link."""
        self.photos[upload_path(user_key, garment_id)] = (content, uploaded_at)

    async def photo(self, user_key: str, garment_id: str) -> bytes:
        content, _ = self.photos.get(upload_path(user_key, garment_id), (b"", None))
        if not content:
            raise PhotoMissing("the photo is gone")
        if len(content) > self._max_bytes:
            raise PhotoTooLarge("the photo is too large")
        return content

    async def has_photo(self, user_key: str, garment_id: str) -> bool:
        return upload_path(user_key, garment_id) in self.photos

    def put_cutout(
        self,
        user_key: str,
        garment_id: str,
        picture: bytes,
        *,
        uploaded_at: datetime = NOW,
    ) -> str:
        path = cutout_path(user_key, garment_id)
        self.cutouts[path] = picture
        self.cutout_times[path] = uploaded_at
        return path

    async def save_cutout(self, user_key: str, garment_id: str, picture: bytes) -> str:
        return self.put_cutout(user_key, garment_id, picture)

    async def cutout(self, user_key: str, garment_id: str) -> bytes:
        picture = self.cutouts.get(cutout_path(user_key, garment_id))
        if picture is None:
            raise PhotoMissing("the picture is gone")
        return picture

    def _delete(self, files: dict, prefix: str, *, exact: bool = False) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        for path in [
            p for p in files if p == prefix or not exact and p.startswith(prefix)
        ]:
            del files[path]

    async def delete_photo(self, user_key: str, garment_id: str) -> None:
        self._delete(self.photos, upload_path(user_key, garment_id), exact=True)

    async def delete_cutout(self, user_key: str, garment_id: str) -> None:
        self._delete(self.cutouts, cutout_path(user_key, garment_id), exact=True)

    async def delete_cutouts(self, user_key: str) -> None:
        self._delete(self.cutouts, cutout_folder(user_key))

    async def delete_all(self, user_key: str) -> None:
        self._delete(self.photos, upload_folder(user_key))
        self._delete(self.cutouts, cutout_folder(user_key))

    def _uploaded_before(self, before: datetime) -> list[str]:
        return [
            path
            for path, (_, uploaded_at) in self.photos.items()
            if path.startswith(CLOSET_UPLOADS) and uploaded_at < before
        ]

    async def uploads_before(self, before: datetime) -> tuple[tuple[str, str], ...]:
        names = self._uploaded_before(before)
        return tuple(found for name in names if (found := split_upload_path(name)))

    async def cutouts_before(self, before: datetime) -> tuple[tuple[str, str], ...]:
        if before.tzinfo is None:
            raise ValueError("before must be timezone-aware")
        return tuple(
            found
            for path in self.cutouts
            if self.cutout_times.get(path, NOW) < before
            and (found := split_cutout_path(path))
        )

    async def delete_stray_uploads(self, before: datetime) -> int:
        strays = [
            name
            for name in self._uploaded_before(before)
            if split_upload_path(name) is None
        ]
        for name in strays:
            del self.photos[name]
        return len(strays)


class InMemoryHuntStore:
    def __init__(self) -> None:
        self._hunts: dict[str, dict[int, Hunt]] = {}

    async def open_hunts(self, user_key: str) -> list[Hunt]:
        hunts = self._hunts.get(user_key, {})
        return sorted(
            (h for h in hunts.values() if h.status == "open"), key=lambda h: h.id
        )

    async def add(self, user_key: str, text: str, now: datetime) -> Hunt:
        hunts = self._hunts.setdefault(user_key, {})
        hunt = opened(max(hunts, default=0) + 1, text, now)
        hunts[hunt.id] = hunt
        return hunt

    def _open(self, user_key: str, hunt_id: int) -> Hunt:
        hunt = self._hunts.get(user_key, {}).get(hunt_id)
        if hunt is None or hunt.status != "open":
            raise HuntNotFound(str(hunt_id))
        return hunt

    async def close(self, user_key: str, hunt_id: int) -> Hunt:
        hunt = self._open(user_key, hunt_id).close()
        self._hunts[user_key][hunt_id] = hunt
        return hunt

    async def acknowledge(
        self, user_key: str, hunt_id: int, piece: str, what: Literal["colour", "budget"]
    ) -> Hunt:
        hunt = self._open(user_key, hunt_id).acknowledge(piece, what)
        self._hunts[user_key][hunt_id] = hunt
        return hunt

    async def forget(self, user_key: str) -> None:
        self._hunts.pop(user_key, None)


class FakeSelfieInbox:
    """Serves `images` by pathname (else `content`), or raises `error`.

    Like the real inbox: a pathname outside the owner's selfie prefix raises
    InvalidPhoto and deletes nothing; any other take deletes, even when it fails.
    """

    content = b"fake-selfie-bytes"

    def __init__(
        self,
        images: Mapping[str, bytes] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._images = dict(images or {})
        self._error = error
        self.takes: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.deleted_owners: list[str] = []
        # blobs staged with put(); take removes one once the ownership check passes
        self.stored: set[str] = set()
        self.discards: list[tuple[str, str]] = []
        # what sweep reports as deleted
        self.stale = 0
        self.sweeps: list[tuple[datetime, timedelta]] = []

    def put(self, pathname: str) -> None:
        """Stage a blob, so a test can see whether it was left in place."""
        self.stored.add(pathname)

    async def take(self, pathname: str, owner: str) -> bytes:
        self.takes.append((pathname, owner))
        if not is_selfie_of(pathname, owner):
            raise InvalidPhoto("not this user's selfie")
        self.stored.discard(pathname)
        try:
            if self._error is not None:
                raise self._error
            return self._images.get(pathname, self.content)
        finally:
            self.deleted.append(pathname)

    async def discard(self, pathname: str, owner: str) -> None:
        self.discards.append((pathname, owner))
        if is_selfie_of(pathname, owner):
            self.deleted.append(pathname)

    async def delete_all(self, owner: str) -> None:
        self.deleted_owners.append(owner)

    async def sweep(self, now: datetime, max_age: timedelta) -> int:
        self.sweeps.append((now, max_age))
        return self.stale


# a selfie in daylight with white paper; measures as a warm, medium study
FAKE_REGION_SAMPLES = RegionSamples(
    skin=(0.87, 0.70, 0.58),
    hair=(0.25, 0.17, 0.12),
    iris=(0.35, 0.28, 0.20),
    image_mean=(0.5, 0.5, 0.5),
    paper=(0.95, 0.95, 0.95),
)


class FakeFaceAnalyser:
    def __init__(
        self,
        samples: RegionSamples = FAKE_REGION_SAMPLES,
        error: Exception | None = None,
    ) -> None:
        self._samples = samples
        self._error = error
        self.calls: list[bytes] = []

    async def analyse(self, image: bytes) -> RegionSamples:
        self.calls.append(image)
        if self._error is not None:
            raise self._error
        return self._samples


# placeholders, not decodable images
FAKE_CUT_GARMENT = CutGarment(
    picture=b"fake-webp",
    on_grey=b"fake-jpeg",
    colors=(GarmentColour(name="navy", lab=lab_of(COLOURS["navy"]), share=1.0),),
)


class FakeGarmentCutter:
    """Gives each photo its scripted result or raises its scripted error; any
    other photo gets FAKE_CUT_GARMENT."""

    def __init__(
        self, scripted: Mapping[bytes, CutGarment | Exception] | None = None
    ) -> None:
        self._scripted = dict(scripted or {})
        self.calls: list[tuple[bytes, bool]] = []

    async def cut(self, photo: bytes, *, allow_print: bool) -> CutGarment:
        self.calls.append((photo, allow_print))
        result = self._scripted.get(photo, FAKE_CUT_GARMENT)
        if isinstance(result, Exception):
            raise result
        return result


FAKE_GARMENT_WORDS = GarmentWords(
    kind=Kind(family="top", type="t_shirt"),
    pattern="plain",
    details=(),
    material="cotton",
)


class FakeGarmentReader:
    """Gives each picture its scripted words or raises its scripted error; any
    other picture gets FAKE_GARMENT_WORDS."""

    def __init__(
        self, scripted: Mapping[bytes, GarmentWords | Exception] | None = None
    ) -> None:
        self._scripted = dict(scripted or {})
        self.calls: list[bytes] = []

    async def read(self, on_grey: bytes) -> GarmentWords:
        self.calls.append(on_grey)
        result = self._scripted.get(on_grey, FAKE_GARMENT_WORDS)
        if isinstance(result, Exception):
            raise result
        return result


class ScriptedIntentReader:
    """Reads preset intents in order (the last one repeats), or raises `error`."""

    def __init__(
        self, intents: Sequence[Intent] = (), error: Exception | None = None
    ) -> None:
        self._intents = list(intents) or [Intent(kind="help")]
        self._error = error
        self.calls: list[tuple[str, IntentContext]] = []

    async def read(self, text: str, context: IntentContext) -> Intent:
        self.calls.append((text, context))
        if self._error is not None:
            raise self._error
        return self._intents[min(len(self.calls), len(self._intents)) - 1]


class ScriptedClassifier:
    """Preset choices and confirmations in order (the last repeats; none preset answers
    None), or raises `error` from both."""

    def __init__(
        self,
        choices: Sequence[str | None] = (),
        confirms: Sequence[bool | None] = (),
        error: Exception | None = None,
    ) -> None:
        self._choices = list(choices)
        self._confirms = list(confirms)
        self._error = error
        self.calls: list[tuple[Any, ...]] = []

    async def choose(
        self, question: str, reply: str, intents: Mapping[str, str]
    ) -> str | None:
        self.calls.append(("choose", question, reply, dict(intents)))
        if self._error is not None:
            raise self._error
        return _nth(self._choices, self._count("choose"))

    async def confirm(
        self, question: str, reply: str, *, instructions: str | None = None
    ) -> bool | None:
        self.calls.append(("confirm", question, reply, instructions))
        if self._error is not None:
            raise self._error
        return _nth(self._confirms, self._count("confirm"))

    def _count(self, kind: str) -> int:
        return sum(1 for call in self.calls if call[0] == kind)


def _nth[T](items: Sequence[T | None], count: int) -> T | None:
    return items[min(count, len(items)) - 1] if items else None


class FactsCall:
    """One ScriptedStylist.reply call, as it was made."""

    def __init__(self, profile: Profile, text: str, intent: Intent) -> None:
        self.profile = profile
        self.text = text
        self.intent = intent


class ScriptedStylist:
    """Preset replies in order (the last one repeats), or raises `error`.

    With no replies it says "Got it." and saves the facts the intent stated.
    """

    def __init__(
        self, replies: Sequence[StylistReply] = (), error: Exception | None = None
    ) -> None:
        self._replies = list(replies)
        self._error = error
        self.calls: list[FactsCall] = []

    async def reply(
        self, *, profile: Profile, text: str, intent: Intent
    ) -> StylistReply:
        self.calls.append(FactsCall(profile, text, intent))
        if self._error is not None:
            raise self._error
        if not self._replies:
            return StylistReply(text="Got it.", facts=intent.facts)
        return self._replies[min(len(self.calls), len(self._replies)) - 1]


class InMemoryConversationBlobs:
    """File names per user and conversation; `put` stands for a D2 writer."""

    def __init__(self, error: Exception | None = None) -> None:
        self._files: dict[str, dict[str, list[str]]] = {}
        self._error = error
        self.deleted_conversations: list[tuple[str, str]] = []
        self.deleted_users: list[str] = []

    def put(self, user_key: str, conversation_id: str, name: str) -> None:
        self._files.setdefault(user_key, {}).setdefault(conversation_id, []).append(
            name
        )

    def names(self, user_key: str) -> tuple[str, ...]:
        files = self._files.get(user_key, {})
        return tuple(sorted(f"{c}/{n}" for c, names in files.items() for n in names))

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        if self._error is not None:
            raise self._error
        self.deleted_conversations.append((user_key, conversation_id))
        self._files.get(user_key, {}).pop(conversation_id, None)

    async def delete_user(self, user_key: str) -> None:
        if self._error is not None:
            raise self._error
        self.deleted_users.append(user_key)
        self._files.pop(user_key, None)


class FakeFragranceDiscovery:
    """The fragrance discovery port, scripted: every call is recorded, nothing
    goes on the network. `fail` maps a method name to the error it raises."""

    def __init__(
        self,
        *,
        pages: Mapping[str, FragrancePage] | None = None,
        lookups: Mapping[str, FragranceLookup | Exception] | None = None,
        alternatives: Sequence[Alternative] = (),
        compared: Sequence[FragranceProfile] = (),
    ) -> None:
        self.calls: list[tuple[str, object]] = []
        self.pages = dict(pages or {})
        self.lookups = dict(lookups or {})
        self.alternative_items = tuple(alternatives)
        self.compared = tuple(compared)
        self.fail: dict[str, Exception] = {}
        # what compare answers, when set; else the compared profiles, bare
        self.comparison: FragranceComparison | None = None

    def _record(self, method: str, payload: object) -> None:
        self.calls.append((method, payload))
        if method in self.fail:
            raise self.fail[method]

    def _page(self, method: str) -> FragrancePage:
        return self.pages.get(method) or FragrancePage(
            items=(), next_cursor=None, total=0
        )

    async def recommend(self, **kwargs: Any) -> FragrancePage:
        self._record("recommend", kwargs)
        return self._page("recommend")

    async def search(self, **kwargs: Any) -> FragrancePage:
        self._record("search", kwargs)
        return self._page("search")

    async def similar(self, provider_id: str, **kwargs: Any) -> FragrancePage:
        self._record("similar", {"provider_id": provider_id, **kwargs})
        return self._page("similar")

    async def alternatives(
        self, provider_id: str, **kwargs: Any
    ) -> tuple[Alternative, ...]:
        self._record("alternatives", {"provider_id": provider_id, **kwargs})
        return self.alternative_items

    async def get(self, ref: FragranceRef) -> FragranceLookup:
        self._record("get", ref)
        answer = self.lookups.get(ref.provider_id or ref.name or "")
        if isinstance(answer, Exception):
            raise answer
        return answer or FragranceLookup(status="not_found", profile=None)

    async def compare(self, provider_ids: Sequence[str]) -> FragranceComparison:
        self._record("compare", tuple(provider_ids))
        if self.comparison is not None:
            return self.comparison
        return FragranceComparison(
            perfumes=tuple(p for p in self.compared if p.id in provider_ids),
            shared_notes=(),
            unique_notes={},
            shared_accords=(),
            differences=(),
            closeness=None,
        )

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


def sync(fn):
    """Run an async test function to completion (the repo has no async plugin)."""

    @functools.wraps(fn)
    def run():
        asyncio.run(fn())

    return run
