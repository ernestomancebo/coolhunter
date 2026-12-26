import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    NamedTuple,
    Protocol,
    runtime_checkable,
)

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    Gone,
    ProductRef,
)
from coolhunter_api.domain.closet import Garment as ClosetGarment
from coolhunter_api.domain.closet import (
    GarmentColour,
    Kind,
    Material,
    Pattern,
    RetakeReason,
)
from coolhunter_api.domain.colour import ColourReadout, RegionSamples, StudyAnswers
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.fragrance import (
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
)
from coolhunter_api.domain.garment import Garment, PersonGarment
from coolhunter_api.domain.hunt import Hunt
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.photo import Box, Person, Photo
from coolhunter_api.domain.profile import (
    BudgetPreference,
    ColourFact,
    CountryFact,
    CurrencyFact,
    Fact,
    FactKind,
    Gender,
    GenderFact,
    MatchPreference,
    Measurements,
    PendingBudget,
    Profile,
    Season,
    SizeFact,
    SizeValue,
    classify_size,
)
from coolhunter_api.platform.errors import AppError, UpstreamError

if TYPE_CHECKING:
    from coolhunter_api.application.agent_context import Turn
    from coolhunter_api.application.chat_tools import ChatTools

Vector = tuple[float, ...]

_MODEL = ConfigDict(frozen=True, extra="forbid")


class FoundGarment(BaseModel):
    model_config = _MODEL

    garment: Garment
    crop: bytes | None = Field(default=None, repr=False, exclude=True)


class Finding(BaseModel):
    model_config = _MODEL

    people: tuple[Person, ...]
    garments: tuple[FoundGarment, ...]
    notes: tuple[str, ...]


class Described(BaseModel):
    model_config = _MODEL

    text: str
    visibility: Literal["clear", "partial", "unclear"]


@runtime_checkable
class GarmentFinder(Protocol):
    version: str

    async def find(self, photo: Photo) -> Finding:
        """Detect people and garments. Raises InvalidPhoto."""
        ...


@runtime_checkable
class Describer(Protocol):
    model_id: str

    async def describe(
        self, crop: bytes, max_chars: int, class_hint: str | None
    ) -> Described:
        """Describe a crop; a None hint sends no label. Raises DescriberFailed."""
        ...


@runtime_checkable
class PersonDescriber(Protocol):
    model_id: str

    async def describe(
        self, person_crop: bytes, max_chars: int
    ) -> tuple[PersonGarment, ...]:
        """List the garments of the one person in a crop. Raises DescriberFailed."""
        ...


@runtime_checkable
class PersonCropper(Protocol):
    async def crop(self, photo: Photo, box: Box) -> bytes:
        """The person's box with a margin and real background, as PNG. Raises InvalidPhoto."""
        ...


@runtime_checkable
class ShoppingSearch(Protocol):
    engine: str

    async def search(self, query: str, gl: str, hl: str) -> tuple[Listing, ...]:
        """Search listings for a query. Raises SearchFailed."""
        ...


@runtime_checkable
class CatalogSearch(Protocol):
    async def search(
        self, query: str, filters: CatalogFilters, cursor: str | None = None
    ) -> CatalogPage:
        """One page of catalog products for a query. Holds no product data at rest.

        Raises UpstreamError on a transport failure and CatalogBusy on a rate
        limit or timeout.
        """
        ...

    async def lookup(
        self, refs: Sequence[ProductRef], country: str
    ) -> tuple[CatalogProduct | Gone, ...]:
        """The current product for each ref, in ref order; Gone when it is unknown.

        Raises UpstreamError on a transport failure and CatalogBusy on a rate
        limit or timeout.
        """
        ...


@runtime_checkable
class FragranceCatalog(Protocol):
    async def search(
        self,
        query: str | None = None,
        accord: str | None = None,
        occasion: str | None = None,
        *,
        limit: int = 15,
    ) -> tuple[FragranceProfile, ...]:
        """Search fragrances. Raises FragranceCatalogUnavailable."""
        ...

    async def lookup(
        self, provider_id: str, *, label: str | None = None
    ) -> FragranceProfile | None:
        """Resolve a provider ID. None represents an unknown fragrance."""
        ...

    async def similar(
        self, profile: FragranceProfile, *, limit: int = 10
    ) -> tuple[FragranceProfile, ...]:
        """Find fragrances similar to a resolved profile."""
        ...


@runtime_checkable
class FragranceDiscovery(Protocol):
    """Provider-independent fragrance discovery.

    Every method raises FragranceNotInIndex when the provider does not cover
    the fragrance or house, FragranceQueryRejected, before sending anything,
    when an input exceeds what the provider accepts (too many items, text too
    long, an id that is not a provider id), and FragranceCatalogUnavailable on
    an outage.
    """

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
        """Personalised picks.

        `likes` and `dislikes` must be provider ids: a bare name is silently
        resolved to one concentration. Saved favourites are therefore resolved
        with `get()` first, costing one call each. Without anything recognised
        the page is `generic`.
        """
        ...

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
    ) -> FragrancePage: ...

    async def similar(
        self,
        provider_id: str,
        *,
        steer: FragranceSteer | None = None,
        gender: FragranceGender | None = None,
        other_houses_only: bool = False,
        limit: int = 6,
        cursor: str | None = None,
    ) -> FragrancePage: ...

    async def alternatives(
        self,
        provider_id: str,
        *,
        closeness: FragranceCloseness | None = None,
        limit: int = 5,
    ) -> tuple[Alternative, ...]: ...

    async def get(self, ref: FragranceRef) -> FragranceLookup: ...

    async def compare(self, provider_ids: Sequence[str]) -> FragranceComparison:
        """Compare 2 to 4 fragrances by provider id."""
        ...


@runtime_checkable
class ThumbnailFetcher(Protocol):
    async def fetch(self, url: str) -> bytes:
        """Download a listing thumbnail. Raises ThumbnailRejected."""
        ...


@runtime_checkable
class Embedder(Protocol):
    name: str
    revision: str

    async def embed(self, images: Sequence[bytes]) -> tuple[Vector, ...]:
        """Return one unit-norm vector per image. Raises nothing domain-specific."""
        ...


@runtime_checkable
class Refiner(Protocol):
    async def rank(
        self,
        crop: Mapping[str, Vector],
        candidates: Sequence[tuple[Listing, Mapping[str, Vector]]],
        top_n: int,
    ) -> tuple[Match, ...]:
        """Rank candidates by RRF across embedders (vectors keyed by embedder name).

        Best first, ranks 1-based. Raises nothing domain-specific.
        """
        ...


@runtime_checkable
class Cache(Protocol):
    async def get(self, key: str) -> str | None:
        """Return the cached value or None. Raises nothing; failures read as a miss."""
        ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        """Store a value for ttl_seconds. Raises nothing; failures are dropped."""
        ...


@runtime_checkable
class QuotaStore(Protocol):
    async def reserve(self, period: str, wanted: int, limit: int) -> int:
        """Atomically add min(wanted, max(limit - used, 0)) to the period count.

        Returns the granted number (0 when nothing remains or wanted is 0).
        No refund. Holds no photo data. Raises nothing domain-specific.
        """
        ...


# the most recent messages a store keeps per Conversation
MAX_STORED_MESSAGES = 200


class ConversationState(BaseModel):
    """What the store holds for one Conversation. Text, numbers and links only."""

    model_config = _MODEL

    session: int
    garments: tuple[StoredGarment, ...]
    listings: Mapping[str, StoredListing]
    messages: tuple[ChatMessage, ...]
    corrections: tuple[Correction, ...]
    budget: Budget | None
    updated_at: datetime


@runtime_checkable
class ConversationStore(Protocol):
    """Chat memory per Conversation, keyed by an opaque hash (never the raw id).

    Holds no image or crop bytes. Every method raises UpstreamError when the store
    fails. A write to a key with nothing stored creates it at session 0; only
    start_session opens a session (1, then 2, ...).
    """

    async def load(
        self, conversation_key: str, message_limit: int = 20
    ) -> ConversationState | None:
        """The stored state with the last message_limit messages, or None if unknown."""
        ...

    async def start_session(
        self,
        conversation_key: str,
        garments: Sequence[StoredGarment],
        listings: Sequence[StoredListing],
        at: datetime,
    ) -> None:
        """A new Photo: replace garments, listings, corrections and budget; keep messages."""
        ...

    async def append_message(
        self, conversation_key: str, message: ChatMessage
    ) -> None: ...

    async def save_listings(
        self,
        conversation_key: str,
        garment_id: int,
        listings: Sequence[StoredListing],
        status: Literal["found", "not_found", "refused"],
        at: datetime,
    ) -> None:
        """Replace one garment's listings and status; the other garments stay as they are."""
        ...

    async def set_budget(
        self, conversation_key: str, budget: Budget, at: datetime
    ) -> None: ...

    async def add_correction(
        self, conversation_key: str, correction: Correction
    ) -> None: ...

    async def forget(self, conversation_key: str) -> None:
        """Delete every row of this key."""
        ...

    async def purge(self, older_than: datetime) -> int:
        """Delete the conversations not updated since older_than; return how many."""
        ...


MAX_REPLY_CHARS = 800
MAX_REPLY_LISTINGS = 9


class AgentReply(BaseModel):
    """What the chat agent says in one turn: plain text and the stored Listings it means.

    Never a link or a price: the renderer prints those from the store by id.
    """

    model_config = _MODEL

    text: str = Field(max_length=MAX_REPLY_CHARS)
    listing_ids: tuple[str, ...] = Field(default=(), max_length=MAX_REPLY_LISTINGS)


@runtime_checkable
class ChatAgent(Protocol):
    async def reply(
        self,
        *,
        state: ConversationState | None,
        new_text: str | None,
        event: Literal["photo", "text"],
        tools: ChatTools,
    ) -> AgentReply:
        """Answer one turn, calling the turn's tools as needed.

        `state` is the memory loaded before this turn; `new_text` is the person's
        message of this turn (None on a photo with no caption). Listing ids not in
        `state` or in this turn's tool results are dropped. Raises ChatFailed.
        """
        ...


@runtime_checkable
class CropStore(Protocol):
    async def put(self, crop: bytes, ttl_seconds: int) -> str:
        """Store a crop and return an opaque ref."""
        ...

    async def get(self, ref: str) -> bytes | None:
        """Return the crop, or None once it has expired."""
        ...


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime:
        """Return the current timezone-aware time."""
        ...


# --- the shopper ---------------------------------------------------------------
#
# Every shopper store is keyed by the user's anonymised key (an HMAC of the Clerk
# user id, see conversation_key.py), never the raw id. Every store method raises
# UpstreamError when the store fails.


@runtime_checkable
class ProfileStore(Protocol):
    """The Profile of each user. No expiry: it lives until the user changes it."""

    async def load(self, user_key: str) -> Profile:
        """The stored Profile, or an empty Profile for an unknown user."""
        ...

    async def save(self, user_key: str, profile: Profile) -> None:
        """Replace the user's Profile with this one."""
        ...

    async def mutate(
        self, user_key: str, change: Callable[[Profile], Profile]
    ) -> Profile:
        """Atomically replace the user's latest Profile with `change(profile)`.

        The read, the transform and the write happen under one per-user lock, so
        concurrent writers never overwrite one another. `change` is synchronous:
        do any slow work (a model call) before, and re-apply only the typed edit
        here. A raised exception leaves the stored Profile as it was. Returns the
        Profile as stored.
        """
        ...

    async def forget(self, user_key: str) -> None:
        """Delete the user's Profile; nothing stored is fine."""
        ...


# a conversation title, trimmed; an untitled conversation has None
ConversationTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class Conversation(BaseModel):
    """One conversation in the history list. `updated_at` moves with each message."""

    model_config = _MODEL

    id: str = Field(min_length=1)
    title: ConversationTitle | None = None
    archived: bool = False
    created_at: AwareDatetime
    updated_at: AwareDatetime


class ConversationMessage(BaseModel):
    """One message of a conversation as the chat app shows it: text plus data parts.

    `parts` are the UI stream's custom data parts (palette swatch, profile card),
    as JSON objects. Never image bytes: a picture is a link to Blob at most.
    """

    model_config = _MODEL

    id: str = Field(min_length=1)
    role: Literal["user", "assistant"]
    text: str = ""
    parts: tuple[dict[str, JsonValue], ...] = ()
    created_at: AwareDatetime


class ConversationRef(NamedTuple):
    user_key: str
    conversation_id: str


@runtime_checkable
class ConversationHistory(Protocol):
    """The chat app's conversation history. A conversation belongs to one user_key.

    A conversation of another user reads as unknown: get_conversation returns None
    and the methods that need the conversation raise ConversationNotFound.
    """

    async def list_conversations(self, user_key: str) -> tuple[Conversation, ...]:
        """The user's conversations, archived ones included, latest activity first."""
        ...

    async def get_conversation(
        self, user_key: str, conversation_id: str
    ) -> Conversation | None: ...

    async def create_conversation(
        self,
        user_key: str,
        at: datetime,
        title: str | None = None,
        conversation_id: str | None = None,
    ) -> Conversation:
        """Open a conversation; the store picks its id unless `conversation_id` is
        given.

        With a `conversation_id` the user already holds, nothing changes and that
        conversation is returned. One another user holds raises ConversationNotFound.
        """
        ...

    async def rename_conversation(
        self, user_key: str, conversation_id: str, title: str
    ) -> None:
        """Raises ConversationNotFound."""
        ...

    async def set_archived(
        self, user_key: str, conversation_id: str, archived: bool
    ) -> None:
        """Archive or unarchive. Raises ConversationNotFound."""
        ...

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        """Delete the conversation and its messages; an unknown conversation is fine."""
        ...

    async def load_messages(
        self, user_key: str, conversation_id: str
    ) -> tuple[ConversationMessage, ...]:
        """Oldest first. Raises ConversationNotFound."""
        ...

    async def append_message(
        self, user_key: str, conversation_id: str, message: ConversationMessage
    ) -> None:
        """Add a message, or replace the one with the same id in place.

        Moves the conversation's updated_at to the message's created_at when later.
        Raises ConversationNotFound.
        """
        ...

    async def expired(self, older_than: datetime) -> tuple[ConversationRef, ...]:
        """The conversations not updated since older_than, in creation order; deletes
        nothing.

        The purge deletes each one's files, then the conversation (delete_conversation).
        """
        ...

    async def forget(self, user_key: str) -> None:
        """Delete every conversation and message of the user."""
        ...


# Where a Colour study stands. "confirmed" is only ever a turn's outcome: once
# the user confirms, the season goes to the Profile and the study is cleared.
StudyStep = Literal["awaiting_selfie", "q_jewellery", "q_tan", "playback", "confirmed"]


class ColourStudy(BaseModel):
    """A Colour study in progress: the readout numbers and answers, never the image.

    `retake_offered`: at playback, the study last asked whether to retake the
    selfie or adjust the answers, not whether the season sounds right.
    """

    model_config = _MODEL

    step: StudyStep
    readout: ColourReadout | None = None
    answers: StudyAnswers = StudyAnswers()
    season: Season | None = None
    retake_offered: bool = False
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _fits_the_step(self) -> ColourStudy:
        if self.step == "confirmed":
            raise ValueError("a confirmed study is cleared, not stored")
        if (self.readout is None) != (self.step == "awaiting_selfie"):
            raise ValueError("a study holds a readout exactly after the selfie")
        if (self.season is None) == (self.step == "playback"):
            raise ValueError("a study holds a season only at playback")
        if self.retake_offered and self.step != "playback":
            raise ValueError("a study offers a retake only at playback")
        return self


@runtime_checkable
class HuntStore(Protocol):
    """The hunts of each user: what they asked the shopper to find over time."""

    async def open_hunts(self, user_key: str) -> list[Hunt]:
        """The open hunts, oldest first."""
        ...

    async def add(self, user_key: str, text: str, now: datetime) -> Hunt:
        """Open a hunt. Raises HuntRejected when the text gives orders or holds a link."""
        ...

    async def close(self, user_key: str, hunt_id: int) -> Hunt:
        """Mark a hunt done. Raises HuntNotFound."""
        ...

    async def acknowledge(
        self,
        user_key: str,
        hunt_id: int,
        piece: str,
        what: Literal["colour", "budget"],
    ) -> Hunt:
        """Record the person's yes to a clash, for one piece. Raises HuntNotFound."""
        ...

    async def forget(self, user_key: str) -> None:
        """Delete every hunt of the user; nothing stored is fine."""
        ...


@dataclass(frozen=True, slots=True)
class ShopperReply:
    """What the model-led shopper answers for one turn: its text, and what its tools did.

    `searches` are the catalog results to show as cards (the model saw only counts);
    `profile` is set when a tool changed the Profile this turn; `study` is the colour
    study's turn when a tool started it; `fragrances` are the fragrance parts to show.
    """

    text: str
    searches: tuple[Any, ...] = ()
    profile: Profile | None = None
    study: Any | None = None
    # `data-fragrances` parts the fragrance tools left, each with an empty
    # search_id that the graph fills when it emits them
    fragrances: tuple[dict[str, JsonValue], ...] = ()


@runtime_checkable
class ShopperAgent(Protocol):
    """The model-led shopper (ADR 0016): one conversation per person, kept by user_key."""

    async def turn(
        self,
        user_key: str,
        text: str,
        now: datetime,
        last_search: Any | None = None,
        conversation_id: str = "",
    ) -> ShopperReply:
        """Raises ChatFailed when no model answered."""
        ...


@runtime_checkable
class WorkingMemory(Protocol):
    """A conversation's working state (the checkpointer), kept by user."""

    async def forget(self, user_key: str) -> None:
        """Delete everything the agent kept for the user; nothing stored is fine."""
        ...


@runtime_checkable
class PendingSearches(Protocol):
    """The garment searches the model-led shopper keeps pending, per conversation,
    in each person's thread."""

    async def expire_pending(self, older_than: datetime) -> int:
        """Drop every pending search last touched before older_than, and any
        earlier copy of it; returns how many were dropped."""
        ...


class HuntNotFound(LookupError):
    """No open hunt has this id."""


@runtime_checkable
class ColourStudyStore(Protocol):
    """At most one Colour study per user."""

    async def load(self, user_key: str) -> ColourStudy | None: ...

    async def save(self, user_key: str, study: ColourStudy) -> None: ...

    async def clear(self, user_key: str) -> None:
        """Drop the study; nothing stored is fine."""
        ...

    async def purge(self, older_than: datetime) -> int:
        """Delete the studies not updated since older_than; return how many."""
        ...


def selfie_prefix(owner: str) -> str:
    """Where the chat app uploads an owner's selfies."""
    return f"selfies/{owner}/"


def is_selfie_of(pathname: str, owner: str) -> bool:
    """True for exactly selfies/{owner}/{name}, with no further path in name."""
    if not owner or "/" in owner or owner in (".", ".."):
        return False
    prefix = selfie_prefix(owner)
    if not pathname.startswith(prefix):
        return False
    name = pathname.removeprefix(prefix)
    return bool(name) and "/" not in name and name not in (".", "..")


@runtime_checkable
class SelfieInbox(Protocol):
    """The user's uploaded photos: each is read once at most, then deleted."""

    async def take(self, pathname: str, owner: str) -> bytes:
        """Read the selfie at pathname, delete it, and return its bytes.

        `owner` is the id the upload path carries (the Clerk user id in D1).
        The blob is deleted before this returns or raises, whatever happens
        after a read was attempted, so the caller never has to. A pathname
        that is not is_selfie_of(owner) raises InvalidPhoto and deletes
        nothing. Raises InvalidPhoto (missing, not an image), PhotoTooLarge,
        UpstreamError.
        """
        ...

    async def discard(self, pathname: str, owner: str) -> None:
        """Delete the upload at pathname without reading it; gone already is fine.

        For a photo that arrives when no Colour study awaits a selfie. A
        pathname that is not is_selfie_of(owner) deletes nothing and raises
        nothing. Raises UpstreamError.
        """
        ...

    async def sweep(self, now: datetime, max_age: timedelta) -> int:
        """Delete every upload older than max_age at now; return how many.

        Catches the photos a failed request left behind. Raises UpstreamError.
        """
        ...

    async def delete_all(self, owner: str) -> None:
        """Delete every selfie under the owner's prefix; none is fine.

        An owner that is not one path segment raises ValueError and deletes
        nothing. Raises UpstreamError.
        """
        ...


@runtime_checkable
class FaceAnalyser(Protocol):
    async def analyse(self, image: bytes) -> RegionSamples:
        """Mean colours of skin, hair, iris, the image and the white paper if found.

        Raises NoFaceFound, TooDark, InvalidPhoto (not a decodable image).
        """
        ...


class CutGarment(BaseModel):
    """One garment cut out of its photo. Neither picture carries metadata."""

    model_config = ConfigDict(frozen=True)

    # kept out of the repr: pictures and colours never reach a log or a trace
    picture: bytes = Field(repr=False)  # WebP with alpha, longest side 768
    on_grey: bytes = Field(repr=False)  # JPEG on #808080
    colors: tuple[GarmentColour, ...] = Field(repr=False)


class NeedsRetake(AppError):
    """The photo cannot be read; the reason says what to change."""

    status = 422
    slug = "needs-retake"

    def __init__(self, reason: RetakeReason) -> None:
        super().__init__()
        self.reason = reason


@runtime_checkable
class GarmentCutter(Protocol):
    async def cut(self, photo: bytes, *, allow_print: bool) -> CutGarment:
        """Cut the garment out of `photo` and read its colours.

        `allow_print` skips the person check, for a garment printed with a person.
        Raises NeedsRetake.
        """
        ...


# stated Facts are checked by building the Fact they become, at a fixed time
_CHECKED_AT = datetime(2000, 1, 1, tzinfo=UTC)


class StatedSize(BaseModel):
    """A size the user stated, before it is saved as a SizeFact."""

    model_config = _MODEL

    garment_class: str
    value: SizeValue

    @model_validator(mode="after")
    def _valid(self) -> StatedSize:
        self.fact(_CHECKED_AT)
        return self

    def fact(self, now: datetime) -> SizeFact:
        return SizeFact(
            **self.model_dump(), notation=classify_size(self.value), confirmed_at=now
        )


class StatedMeasurements(BaseModel):
    """Measurements the user stated, in centimetres; merged into the known ones."""

    model_config = _MODEL

    height_cm: Decimal | None = None
    chest_cm: Decimal | None = None
    waist_cm: Decimal | None = None
    hips_cm: Decimal | None = None
    inseam_cm: Decimal | None = None

    @model_validator(mode="after")
    def _valid(self) -> StatedMeasurements:
        self.fact(_CHECKED_AT)
        return self

    def fact(self, now: datetime, known: Measurements | None = None) -> Measurements:
        """These measurements over the known ones (stated values win)."""
        base = {} if known is None else known.model_dump(exclude={"confirmed_at"})
        stated = self.model_dump(exclude_none=True)
        return Measurements(**(base | stated), confirmed_at=now)


class StatedBudget(BaseModel):
    """A budget the user stated: a max price, or the middle price band.

    `currency` is None when the message named none ("under 80"): the shopper
    reuses the Profile's budget currency, or asks and keeps a PendingBudget.
    """

    model_config = _MODEL

    kind: Literal["max_price", "middle_band"]
    max_price: Decimal | None = None
    currency: str | None = None

    @model_validator(mode="after")
    def _valid(self) -> StatedBudget:
        if self.currency is None:
            self.pending(_CHECKED_AT)
        else:
            self.fact(_CHECKED_AT)
        return self

    def fact(self, now: datetime, currency: str | None = None) -> BudgetPreference:
        """The budget in its stated currency, else in `currency`; one is needed."""
        code = self.currency or currency
        if code is None:
            raise ValueError("a budget needs a currency")
        return self.pending(now).with_currency(code, now)

    def pending(self, now: datetime) -> PendingBudget:
        return PendingBudget(kind=self.kind, max_price=self.max_price, stated_at=now)


class StatedFacts(BaseModel):
    """Facts a message states: what to set, to confirm as still true, or to forget."""

    model_config = _MODEL

    sizes: tuple[StatedSize, ...] = ()
    measurements: StatedMeasurements | None = None
    budget: StatedBudget | None = None
    match: Literal["exact", "style"] | None = None
    season: Season | None = None
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    gender: Gender | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    confirm: tuple[FactKind, ...] = ()
    forget: tuple[FactKind, ...] = ()
    # garment classes whose size to forget
    forget_sizes: tuple[str, ...] = ()

    @property
    def sets_anything(self) -> bool:
        return bool(
            self.sizes
            or self.measurements is not None
            or self.budget is not None
            or self.match is not None
            or self.season is not None
            or self.country is not None
            or self.gender is not None
            or self.currency is not None
        )

    @property
    def is_empty(self) -> bool:
        return not (
            self.sets_anything or self.confirm or self.forget or self.forget_sizes
        )

    def facts(self, now: datetime, known: Profile | None = None) -> tuple[Fact, ...]:
        """The Facts to set, confirmed at now; measurements merge with `known`'s,
        and a budget without a currency takes `known`'s budget currency."""
        facts: list[Fact] = [size.fact(now) for size in self.sizes]
        if self.measurements is not None:
            base = None if known is None else known.measurements
            facts.append(self.measurements.fact(now, base))
        if self.budget is not None:
            # no currency stated: the known budget's, else it waits (apply_stated)
            known_budget = None if known is None else known.budget
            currency = None if known_budget is None else known_budget.currency
            if self.budget.currency is not None or currency is not None:
                facts.append(self.budget.fact(now, currency))
        if self.match is not None:
            facts.append(MatchPreference(value=self.match, confirmed_at=now))
        if self.season is not None:
            facts.append(ColourFact(season=self.season, confirmed_at=now))
        if self.country is not None:
            facts.append(CountryFact(code=self.country, confirmed_at=now))
        if self.gender is not None:
            facts.append(GenderFact(value=self.gender, confirmed_at=now))
        if self.currency is not None:
            facts.append(CurrencyFact(code=self.currency, confirmed_at=now))
        return tuple(facts)


IntentKind = Literal[
    "find",
    "pick",
    "revise",
    "correction",
    "profile",
    "colour_study",
    "forget",
    "help",
]


class IntentContext(BaseModel):
    """What the Router may know besides the message itself. No ids, no profile."""

    model_config = _MODEL

    study_step: StudyStep | None = None
    has_image: bool = False
    # the shopper's last message, so a bare "yes" can be read against it
    last_reply: str | None = None


class SearchAsk(BaseModel):
    """What a find or revise message asks of a catalog search, each part optional."""

    model_config = _MODEL

    garment_class: str | None = None
    colour: str | None = None
    gender: Literal["Female", "Male", "Unisex"] | None = None
    # "show me more" of the last results
    more: bool = False


class Intent(BaseModel):
    """The Router's reading of one message."""

    model_config = _MODEL

    kind: IntentKind
    facts: StatedFacts = StatedFacts()
    # people the user names, 1-based as on the Boxed photo ("person 2")
    persons: tuple[int, ...] = ()
    # garments in the user's words ("the jacket")
    garments: tuple[str, ...] = ()
    query: str | None = None
    search: SearchAsk = SearchAsk()


class GarmentWords(BaseModel):
    """What a garment's picture shows, each word from its closed list."""

    model_config = ConfigDict(frozen=True)

    kind: Kind
    pattern: Pattern | None
    details: tuple[str, ...]
    material: Material | None


@runtime_checkable
class GarmentReader(Protocol):
    async def read(self, on_grey: bytes) -> GarmentWords:
        """Name the garment in `on_grey`, the cutout on grey. Raises UpstreamError."""
        ...


@runtime_checkable
class IntentReader(Protocol):
    async def read(self, text: str, context: IntentContext) -> Intent:
        """One model call with structured output. Raises ChatFailed."""
        ...


class ClassifierFailed(UpstreamError):
    """Every decision model failed or timed out."""

    slug = "classifier-failed"


@runtime_checkable
class IntentClassifier(Protocol):
    async def choose(
        self, question: str, reply: str, intents: Mapping[str, str]
    ) -> str | None:
        """The intent (a key of `intents`) the reply expresses, or None.

        Raises ClassifierFailed.
        """
        ...

    async def confirm(
        self, question: str, reply: str, *, instructions: str | None = None
    ) -> bool | None:
        """True for a clear yes to the question, False for a clear no, None otherwise.

        `instructions` is what to ask the reply when "does it answer yes?" is not
        it (whether it names a currency, say); None asks for a yes.

        Raises ClassifierFailed.
        """
        ...


class StylistReply(BaseModel):
    """The Stylist's answer: what to say, and the Facts to set, confirm or forget."""

    model_config = _MODEL

    text: str = Field(min_length=1, max_length=MAX_REPLY_CHARS)
    facts: StatedFacts = StatedFacts()


@runtime_checkable
class Stylist(Protocol):
    async def reply(
        self, *, profile: Profile, text: str, intent: Intent
    ) -> StylistReply:
        """Answer a profile message. Changes nothing itself. Raises ChatFailed."""
        ...


@runtime_checkable
class ConversationBlobs(Protocol):
    """Files kept for a conversation (Boxed photos, crops) under the user's prefix."""

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        """Delete every file of one conversation; none is fine."""
        ...

    async def delete_user(self, user_key: str) -> None:
        """Delete every conversation file of the user; none is fine."""
        ...


class Summariser(Protocol):
    async def __call__(self, summary: str | None, older: Sequence[Turn]) -> str:
        """The earlier summary and the turns after it, as one new summary."""
        ...


class ClosetSettings(BaseModel):
    """What the person has said about their closet. None means not asked yet."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    keep_pictures: bool | None = None
    pictures_wording: int | None = None
    pictures_answered_at: AwareDatetime | None = None
    roles: Mapping[str, bool] = Field(default_factory=dict)


class Claim(BaseModel):
    """The right to read one garment's photo, until it is released or lapses."""

    model_config = ConfigDict(frozen=True)

    user_key: str
    garment: ClosetGarment
    attempt: int


ClaimResult = Claim | Literal["gone", "busy"]


@runtime_checkable
class ClosetStore(Protocol):
    """Garments and closet settings. Another user's garment reads as unknown.

    claim, release, stale and existing serve the background reading and the sweep,
    which work from garment ids and never from a user's request.
    """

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
        """Add all of them or none. `daily` counts today's reservations, deleted
        ones included; `closet` counts the garments held now.

        `replaces` is for a retake, with exactly one new garment: the old one is
        deleted as the new one is added and does not count as held. A refusal
        keeps it.

        `carry` also belongs to a retake: it gets the old garment as stored and the
        new one, and returns what to add, under the new one's id. No change to the
        old garment can land between that read and its deletion. What it raises
        refuses the retake.

        Raises DailyLimitReached, ClosetFull, GarmentNotFound for `replaces`, and
        ValueError when `replaces` comes with another number of garments, or
        `carry` without `replaces` or changing the id.
        """
        ...

    async def garments(self, user_key: str) -> tuple[ClosetGarment, ...]:
        """Oldest first, reservations included."""
        ...

    async def garment(self, user_key: str, garment_id: str) -> ClosetGarment:
        """Raises GarmentNotFound."""
        ...

    async def mutate(
        self,
        user_key: str,
        changes: Mapping[str, Callable[[ClosetGarment], ClosetGarment]],
    ) -> tuple[ClosetGarment, ...]:
        """Apply every change to the garment as stored, all or none, and return the
        results in the order of `changes`. Raises GarmentNotFound."""
        ...

    async def mark_queued(
        self,
        user_key: str,
        ids: Sequence[str],
        now: datetime,
        stuck_after: timedelta,
    ) -> tuple[str, ...]:
        """Queue the reserved garments and those queued longer than `stuck_after`,
        and return their ids, each with its attempts back at none. The others are
        left alone. Raises GarmentNotFound, queuing nothing."""
        ...

    async def stuck(self, user_key: str, before: datetime) -> frozenset[str]:
        """The ids queued since before `before`."""
        ...

    async def claim(
        self, garment_id: str, now: datetime, *, lease: timedelta, at_once: int
    ) -> ClaimResult:
        """Take a queued garment for `lease`. "gone" when there is nothing to read,
        "busy" while it is taken or `at_once` garments already are."""
        ...

    async def release(self, garment_id: str) -> None: ...

    async def delete(self, user_key: str, garment_id: str) -> None:
        """Raises GarmentNotFound."""
        ...

    async def settings(self, user_key: str) -> ClosetSettings: ...

    async def change_settings(
        self, user_key: str, change: Callable[[ClosetSettings], ClosetSettings]
    ) -> ClosetSettings: ...

    async def stale(self, before: datetime) -> tuple[tuple[str, ClosetGarment], ...]:
        """(user_key, garment) for every one reserved or queued since before."""
        ...

    async def existing(self, ids: Sequence[str]) -> frozenset[str]:
        """Which of these ids still have a garment."""
        ...

    async def forget(self, user_key: str) -> None:
        """Delete the user's garments and empty their settings. Today's count of
        reservations stays, so forgetting does not renew the daily limit."""
        ...

    async def purge_settings(self, today: date) -> int:
        """Delete everyone's emptied settings whose count is from before `today`,
        or that never had one; return how many."""
        ...


# Uploads and cutouts live apart: a link is only ever issued under CLOSET_UPLOADS,
# and CLOSET_CUTOUTS is written by the API alone.
CLOSET_UPLOADS = "closet-uploads/"
CLOSET_CUTOUTS = "closet/"
_GARMENT_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_USER_KEY = re.compile(r"[A-Za-z0-9_-]+")


def is_garment_id(value: str) -> bool:
    """Whether value is a lower-case UUID, the only form a garment id takes."""
    return _GARMENT_ID.fullmatch(value) is not None


def _closet_folder(root: str, user_key: str) -> str:
    # neither message quotes its input: paths and keys never reach logs
    if not _USER_KEY.fullmatch(user_key):
        raise ValueError("user_key must be one plain path segment")
    return f"{root}{user_key}/"


def _closet_path(root: str, user_key: str, garment_id: str) -> str:
    if not _GARMENT_ID.fullmatch(garment_id):
        raise ValueError("garment_id must be a lower-case UUID")
    return _closet_folder(root, user_key) + garment_id


def upload_folder(user_key: str) -> str:
    return _closet_folder(CLOSET_UPLOADS, user_key)


def cutout_folder(user_key: str) -> str:
    return _closet_folder(CLOSET_CUTOUTS, user_key)


def upload_path(user_key: str, garment_id: str) -> str:
    """closet-uploads/{user_key}/{garment_id}, where the photo is uploaded."""
    return _closet_path(CLOSET_UPLOADS, user_key, garment_id)


def cutout_path(user_key: str, garment_id: str) -> str:
    """closet/{user_key}/{garment_id}, where the cutout is kept."""
    return _closet_path(CLOSET_CUTOUTS, user_key, garment_id)


def parse_upload_path(pathname: str, user_key: str) -> str | None:
    """The garment id when pathname is exactly this person's upload path for one,
    else None."""
    if not _USER_KEY.fullmatch(user_key):
        return None
    prefix = upload_folder(user_key)
    garment_id = pathname.removeprefix(prefix)
    if not pathname.startswith(prefix) or not _GARMENT_ID.fullmatch(garment_id):
        return None
    return garment_id


def split_upload_path(pathname: str) -> tuple[str, str] | None:
    """(user_key, garment_id) when pathname is anyone's upload path, else None."""
    return _split_closet_path(CLOSET_UPLOADS, pathname)


def split_cutout_path(pathname: str) -> tuple[str, str] | None:
    """(user_key, garment_id) when pathname is anyone's cutout path, else None."""
    return _split_closet_path(CLOSET_CUTOUTS, pathname)


def _split_closet_path(root: str, pathname: str) -> tuple[str, str] | None:
    user_key, _, garment_id = pathname.removeprefix(root).partition("/")
    if (
        not pathname.startswith(root)
        or not _USER_KEY.fullmatch(user_key)
        or not _GARMENT_ID.fullmatch(garment_id)
    ):
        return None
    return user_key, garment_id


@runtime_checkable
class ClosetFiles(Protocol):
    """The closet's pictures. Every path is made from a user_key and a garment id,
    never taken from a request."""

    async def photo(self, user_key: str, garment_id: str) -> bytes:
        """The uploaded photo, which stays. Raises PhotoMissing, PhotoTooLarge,
        UpstreamError."""
        ...

    async def has_photo(self, user_key: str, garment_id: str) -> bool:
        """Whether anything was uploaded for the garment. Raises UpstreamError."""
        ...

    async def save_cutout(self, user_key: str, garment_id: str, picture: bytes) -> str:
        """Keep a WebP cutout, over any earlier one, and return its path.
        Raises UpstreamError."""
        ...

    async def cutout(self, user_key: str, garment_id: str) -> bytes:
        """Raises PhotoMissing, UpstreamError."""
        ...

    async def delete_photo(self, user_key: str, garment_id: str) -> None:
        """Gone already is fine, as for every delete here. Raises UpstreamError."""
        ...

    async def delete_cutout(self, user_key: str, garment_id: str) -> None: ...

    async def delete_cutouts(self, user_key: str) -> None: ...

    async def delete_all(self, user_key: str) -> None:
        """The person's uploads and cutouts."""
        ...

    async def uploads_before(self, before: datetime) -> tuple[tuple[str, str], ...]:
        """(user_key, garment_id) of every upload made before `before`."""
        ...

    async def cutouts_before(self, before: datetime) -> tuple[tuple[str, str], ...]:
        """(user_key, garment_id) of every cutout last saved before `before`."""
        ...

    async def delete_stray_uploads(self, before: datetime) -> int:
        """Delete what was put under CLOSET_UPLOADS before `before` at a name that
        is no upload path, so uploads_before cannot name it; return how many."""
        ...
