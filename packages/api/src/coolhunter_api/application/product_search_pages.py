"""The next provider batch of a catalog search the conversation recorded.

A search's data-products part (find_products.search_record) is its durable
reference: the results workspace shows the part's own refs first, then asks here
for each further batch. A page never asks the model, never writes to the
conversation and never touches the agent's pending chat context: it makes one
provider call (FindProducts.page) with the recorded query, filters, request and
rank criteria, unchanged. A batch whose every product was excluded comes back
empty with its cursor, never read past; the client pages on.

Ownership is the conversation's: the part is found only by loading the
signed-in user's conversation, so another user's, a deleted or a purged one
reads as ConversationNotFound. The reference dies with its message; nothing
else is stored. The cursor stays the provider's own, opaque and length-capped:
for the first further batch it is the one the part holds, for later ones the
one the last page returned, which only the client keeps. A tampered cursor can
therefore only page the recorded query and filters of the caller's own search,
never anyone else's data.

A cursor the provider no longer takes is StaleSearchPage, carrying the search's
first batch fetched again (at most two provider calls: the cursor and the
restart, never read past). The client replaces its pages with that batch; it is
never shown as the next one. An outage the restart call happens to survive
reads as stale too: the provider's errors do not say which it was.

A part stored before searches had ids is addressed as `<message id>.<n>`, n
being the part's place in the message as the history serves it (its text first).
"""

import re
from dataclasses import dataclass

from coolhunter_api.application.find_products import (
    Busy,
    FindProducts,
    LastSearch,
    NoResults,
    Results,
    read_search,
)
from coolhunter_api.application.ports import (
    ConversationHistory,
    ConversationMessage,
    ProfileStore,
)
from coolhunter_api.domain.catalog import ProductRef
from coolhunter_api.domain.garment_style_match import GarmentRankContext, StyleMatch
from coolhunter_api.platform.errors import (
    CatalogBusy,
    SearchNotFound,
    StalePage,
    UpstreamError,
)

__all__ = [
    "MAX_CURSOR",
    "ProductSearchPage",
    "ProductSearchPages",
    "StaleSearchPage",
    "is_cursor",
    "is_search_id",
    "legacy_search_id",
]

# the longest provider cursor taken back
MAX_CURSOR = 2048
# a generated id, or a legacy part's `<message id>.<n>`
_SEARCH_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}(?:\.[0-9]{1,3})?$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def is_search_id(value: object) -> bool:
    return isinstance(value, str) and _SEARCH_ID.match(value) is not None


def is_cursor(value: object) -> bool:
    """An opaque provider cursor: 1 to MAX_CURSOR characters, no control character."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_CURSOR
        and _CONTROL.search(value) is None
    )


def legacy_search_id(message: ConversationMessage, index: int) -> str:
    """The reference of `message.parts[index]`, a part stored without a search id:
    its place in the message as the history serves it, after the message's text."""
    return f"{message.id}.{index + (1 if message.text else 0)}"


@dataclass(frozen=True)
class ProductSearchPage:
    # the batch's ranked unique refs, best first; empty at the end
    items: tuple[ProductRef, ...]
    # one per item, in the same order
    matches: tuple[StyleMatch, ...]
    # the provider's cursor for the batch after this one; None at the end
    next_cursor: str | None


_END = ProductSearchPage(items=(), matches=(), next_cursor=None)


class StaleSearchPage(StalePage):
    """The cursor expired: `restart` is the search's first batch, fetched again
    with the recorded criteria. The caller replaces its pages with it; it is never
    the batch after the one shown."""

    def __init__(self, restart: ProductSearchPage) -> None:
        super().__init__("the cursor expired")
        self.restart = restart


def _recorded(
    messages: tuple[ConversationMessage, ...], search_id: str
) -> LastSearch | None:
    for message in messages:
        for index, part in enumerate(message.parts):
            if part.get("type") != "data-products":
                continue
            data = part.get("data")
            if not isinstance(data, dict):
                continue
            stored = data.get("search_id")
            if stored == search_id or (
                not isinstance(stored, str)
                and legacy_search_id(message, index) == search_id
            ):
                return read_search(data)
    return None


class ProductSearchPages:
    def __init__(
        self,
        conversations: ConversationHistory,
        profiles: ProfileStore,
        find: FindProducts,
    ) -> None:
        self._conversations = conversations
        self._profiles = profiles
        self._find = find

    async def __call__(
        self,
        user_key: str,
        conversation_id: str,
        search_id: str,
        cursor: str | None,
    ) -> ProductSearchPage:
        """The batch after `cursor`. Raises ConversationNotFound, SearchNotFound,
        StaleSearchPage (with the restarted batch), CatalogBusy, UpstreamError,
        and ValueError for a bad cursor."""
        if cursor is not None and not is_cursor(cursor):
            raise ValueError("not a provider cursor")
        messages = await self._conversations.load_messages(user_key, conversation_id)
        search = _recorded(messages, search_id) if is_search_id(search_id) else None
        if search is None:
            raise SearchNotFound("no such search")
        if cursor is None or search.cursor is None:
            # the recorded batch was the last: nothing to ask the provider
            return _END
        if search.rank_context is None:
            search = await self._legacy_context(user_key, search)
        found = await self._find.page(search, cursor)
        match found:
            case Results():
                page = ProductSearchPage(
                    items=found.items,
                    matches=found.reasons,
                    next_cursor=found.search.cursor,
                )
                if found.fresh_restart:
                    raise StaleSearchPage(page)
                return page
            case NoResults():
                # every candidate excluded can still leave more to read
                page = ProductSearchPage((), (), found.search.cursor)
                if found.fresh_restart:
                    raise StaleSearchPage(page)
                return page
            case Busy():
                raise CatalogBusy("the catalog is busy")
            case _:
                raise UpstreamError("the catalog answered out of turn")

    async def _legacy_context(self, user_key: str, search: LastSearch) -> LastSearch:
        """A part stored before rank criteria were kept ranks by its filters' sizes
        and colours, and by the shopper's current season when the search was their
        own; nothing else of the profile."""
        request = search.request
        season = None
        if request is None or request.scope == "self":
            profile = await self._profiles.load(user_key)
            season = profile.colour.season if profile.colour is not None else None
        mode = request.mode if request is not None and request.mode else "style"
        context = GarmentRankContext(season=season, mode=mode)
        return search.model_copy(update={"rank_context": context})
