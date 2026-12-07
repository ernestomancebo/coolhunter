from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.garment import Garment, PersonGarment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.photo import Box, Person, Photo

if TYPE_CHECKING:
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
