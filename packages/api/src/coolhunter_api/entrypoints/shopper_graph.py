"""One shopper chat turn as a LangGraph graph (ADR 0003): the use cases hold the logic.

    listen -> route -> colorist | stylist | finder | coming_soon | forget | help -> respond

`listen` reads the conversation's last assistant message, the Colour study step,
whether a budget waits for its currency and whether "delete everything?" waits
for its answer, then appends the user's message (an unknown conversation raises
ConversationNotFound before any model call). `route` asks the IntentReader once
and picks a node with choose_route; while the study waits on a text reply, it
asks the study to classify the reply at the same time, and the Colorist acts on
that label. `respond` appends the reply to the conversation, unless "forget me"
just deleted it.

"Forget me" with no fact named asks CONFIRM_FORGET and notes when on the
Profile, with the conversation it asked in. Only a clear yes (the
IntentClassifier confirms it) in that conversation within FORGET_ANSWER_WINDOW
deletes anything, and that answer decides the turn before any other routing; a
clear no says NOTHING_DELETED. Anything else (an unclear answer, a failed
classifier, an image, an expired request, a message in another conversation)
drops the request and the message is routed as read.

The use cases reach the nodes through the graph's runtime context (ShopperDeps),
so one compiled graph serves every request. The graph compiles without a
checkpointer: everything that lasts lives in our stores. An uploaded image is a
pathname, never bytes; only the Colorist reads it, through the SelfieInbox. Any
other image (no study awaits a selfie, or the Router failed) is deleted unread.

The reply carries data parts for the chat app, each shaped as an AI SDK UI data
part, {"type": "data-<name>", "data": {...}}:

- data-study   {"step": StudyStep | None}: after every Colorist turn; None means
  no study is going on (cancelled, or never started).
- data-palette {"season", "colours", "confirmed"}: at playback (confirmed false)
  and once the user confirms (confirmed true).
- data-profile {"summary"}: after the Profile changed (Facts saved or forgotten,
  a season confirmed, "forget me"); "" for an empty Profile. Only "forget me"
  adds "forgotten": true: the web app clears its results workspace on it, not
  on an empty summary (forgetting the last fact also empties the Profile).
- data-products {"search_id", "search_title", "query", "filters", "cursor",
  "items": [{"product_id", "variant_id"}], "matches": [{"reasons",
  "unverified"}], "request", "rank_context"}: after a catalog search (items
  empty when nothing matched), from the routed finder and the agent alike. Only
  our references to the catalog: no title, price, shop or URL is stored. It is
  the search's durable reference: the results workspace pages it through
  product_search_pages without a turn. last_search() reads the newest one back
  for "show me more" and "under 50".

`find` and `revise` reach the finder only while the catalog is on
(ShopperDeps.catalog_enabled, with FindProducts wired); otherwise they are
coming soon, worded as before search existed. The finder's reply is built in
code from the phrasebook: counts, the garment words, the size, the max price
and its currency, and the country; never an item's price, shop or title. Facts
the message states are offered for saving after it. A find with nothing to
search for asks what, and "more" after the last page says that was everything;
neither calls the catalog, and a message is never searched as typed.

The graph's fixed lines (PHRASES) are said through the Phrasebook in ShopperDeps.
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypedDict

import structlog
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, JsonValue

from coolhunter_api.application.colour_study import ColourStudyFlow, StudyTurn
from coolhunter_api.application.facts import (
    ASK_CURRENCY,
    CURRENCY_ANSWER,
    FactsTurn,
    offer_line,
)
from coolhunter_api.application.find_products import (
    Busy,
    Exhausted,
    FindProducts,
    LastSearch,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    NoResults,
    Results,
    read_search,
    search_record,
)
from coolhunter_api.application.forget_me import (
    CONFIRM_FORGET,
    NOTHING_DELETED,
    ForgetMe,
)
from coolhunter_api.application.phrasebook import AS_WRITTEN, Phrase, Phrasebook
from coolhunter_api.application.ports import (
    ClassifierFailed,
    ColourStudyStore,
    ConversationHistory,
    ConversationMessage,
    Intent,
    IntentClassifier,
    IntentContext,
    IntentReader,
    ProfileStore,
    SelfieInbox,
    ShopperAgent,
    StudyStep,
)
from coolhunter_api.domain.catalog import CatalogFilters
from coolhunter_api.domain.profile import FACT_KINDS, Profile
from coolhunter_api.infrastructure import turn_cost
from coolhunter_api.infrastructure.shopper_agent import PROMPT_NAME
from coolhunter_api.platform.errors import ChatFailed, UpstreamError

# the kinds that, all named, read as "forget me"; the kinds added later (country,
# gender, currency, personal_style, fragrance) are optional
_FORGET_ALL_KINDS = frozenset(FACT_KINDS) - {
    "country",
    "gender",
    "currency",
    "personal_style",
    "fragrance",
}

Route = Literal[
    "colorist", "stylist", "finder", "coming_soon", "forget", "help", "agent"
]
DataPart = dict[str, JsonValue]
_log = structlog.get_logger()

HELP = (
    "Here's what I can do today: search shops for clothes you describe in words, "
    "with your sizes, budget and colours applied; keep your sizes, your budget, "
    "and whether you want the exact item or the same style; find your colours "
    'with a colour study from one selfie; and forget one detail, or say "forget '
    'me" to delete everything. Shopping from a photo and picking between results '
    "come next."
)
COMING_SOON = (
    "Shopping from an outfit photo and picking between results arrive in the next "
    "update. For now, describe what you're after in words and I'll search shops "
    "for it."
)
# help and "coming soon" while the catalog is off: search is not live yet
HELP_BEFORE_SEARCH = (
    "Here's what I can do today: keep your sizes, your budget, and whether you "
    "want the exact item or the same style; find your colours with a colour "
    'study from one selfie; and forget one detail, or say "forget me" to '
    "delete everything. Shopping for clothes comes next."
)
SEARCH_SOON = (
    "Searching for clothes arrives in the next update. For now I can keep your "
    "sizes, budget and exact-or-style preference, and find your colours."
)
# the finder's lines; the slots are filled in code (_fill), never with an item's
# price, shop or title
FOUND = "I found {count} for {what}, from shops that ship to {country}{applied}."
FOUND_FRESH = (
    "The earlier list had moved on, so these are new: {count} for {what}, from "
    "shops that ship to {country}{applied}."
)
NONE_FOUND = (
    "Nothing came up for {what} from shops that ship to {country}{applied}. "
    "Shall I drop a filter and look again?"
)
NONE_FOUND_PLAIN = (
    "Nothing came up for {what} from shops that ship to {country}. Could you "
    "describe it in other words?"
)
NONE_MATCHED_EXCLUSIONS = (
    "None of the first results for {what} from shops that ship to "
    "{country}{applied} avoided what you've ruled out, but there are more. "
    "Shall I look further?"
)
ASK_COUNTRY = (
    "Which country should I search shops that ship to? Tell me, then ask for it again."
)
CATALOG_BUSY = "Search providers aren't answering right now. Please try again shortly."
EXHAUSTED = "That's everything I found for {what}. Want me to try different words?"
ASK_WHAT = "What are you looking for? A garment, a colour or a style is enough."
_SLOTS = ("{count}", "{what}", "{country}", "{applied}")
# {what} when the search words match a message as the user typed it: the reply
# never quotes a whole message back
SEARCH_WORDS = "your search"
_GENDER_WORDS = {"Female": "for women", "Male": "for men", "Unisex": "unisex"}
OUTFIT_PHOTO_SOON = (
    "Shopping from an outfit photo arrives in the next update. If that was a "
    "selfie for your colours, ask me to find your colours first and send it then."
)
NOT_UNDERSTOOD = "Sorry, I couldn't understand that. Could you try again?"
# the fixed lines, and the words every wording of each must keep
PHRASES: tuple[Phrase, ...] = (
    Phrase(
        HELP,
        (
            "search",
            "in words",
            "sizes",
            "budget",
            "exact",
            "style",
            "colours",
            "selfie",
            "forget me",
            "photo",
        ),
    ),
    Phrase(COMING_SOON, ("outfit photo", "next update", "in words", "search")),
    Phrase(
        HELP_BEFORE_SEARCH,
        ("sizes", "budget", "exact", "style", "colours", "selfie", "forget me"),
    ),
    Phrase(SEARCH_SOON, ("next update", "sizes", "budget", "colours")),
    Phrase(FOUND, _SLOTS),
    Phrase(FOUND_FRESH, (*_SLOTS, "moved on", "new")),
    Phrase(NONE_FOUND, ("{what}", "{country}", "{applied}", "drop")),
    Phrase(NONE_FOUND_PLAIN, ("{what}", "{country}", "other words")),
    Phrase(
        NONE_MATCHED_EXCLUSIONS,
        ("{what}", "{country}", "{applied}", "ruled out", "more", "look further"),
    ),
    Phrase(ASK_COUNTRY, ("Which country should I search shops that ship to?",)),
    Phrase(CATALOG_BUSY, ("try again shortly",)),
    Phrase(EXHAUSTED, ("{what}", "everything", "different words")),
    Phrase(ASK_WHAT, ("garment", "colour", "style")),
    Phrase(OUTFIT_PHOTO_SOON, ("outfit photo", "next update", "find your colours")),
    Phrase(NOT_UNDERSTOOD, ("try again",)),
)

# steps where the study has asked a question, so a text message answers it
_ASKING: frozenset[StudyStep] = frozenset({"q_jewellery", "q_tan", "playback"})


def choose_route(
    intent: Intent | None,
    step: StudyStep | None,
    has_image: bool,
    currency_answer: bool = False,
    study_choice: str | None = None,
    catalog: bool = False,
    agent: bool = False,
) -> Route:
    """Pick the node for one message.

    An image is a selfie only while the study awaits one; any other image is an
    outfit photo, which is coming soon. A message that names a currency while a
    budget waits for one (`currency_answer`) answers that question, whatever the
    Router read. While the study has asked a question, the label the study read
    (`study_choice`) decides: "help" and "forget" go to their nodes, any other
    label answers the study; with no label the message is routed as read, as if
    no study were going on. While the study awaits a selfie, only "cancel" and
    "restart" go to the study. `find` and `revise` go to the finder while the
    `catalog` is on; `pick` and `correction` are coming soon either way.

    With the model-led `agent` on there is no Router and `intent` is None: the code
    gates stay (an image, the study's own questions, the answer to "delete
    everything?"), and every other message is the agent's, which reads it itself and
    starts the colour study or the "delete everything?" question through its tools.
    """
    if has_image:
        return "colorist" if step == "awaiting_selfie" else "coming_soon"
    if currency_answer and not agent:
        return "stylist"
    if step in _ASKING and study_choice is not None:
        match study_choice:
            case "help":
                return "help"
            case "forget":
                return "forget"
            case _:
                return "colorist"
    if step == "awaiting_selfie" and study_choice in ("cancel", "restart"):
        return "colorist"
    if agent:
        return "agent"
    assert intent is not None
    match intent.kind:
        case "colour_study":
            return "colorist"
        case "profile":
            return "stylist"
        case "forget":
            return "forget"
        case "help":
            return "help"
        case "find" | "revise":
            return "finder" if catalog else "coming_soon"
        case "pick" | "correction":
            return "coming_soon"


@dataclass(frozen=True, slots=True)
class ShopperDeps:
    """The use cases and stores a turn runs on: the graph's runtime context."""

    intents: IntentReader
    facts: FactsTurn
    study: ColourStudyFlow
    forget_me: ForgetMe
    conversations: ConversationHistory
    studies: ColourStudyStore
    profiles: ProfileStore
    inbox: SelfieInbox
    classifier: IntentClassifier
    phrases: Phrasebook = AS_WRITTEN
    # catalog search; find and revise reach it only while catalog_enabled
    find_products: FindProducts | None = None
    catalog_enabled: bool = False
    # the model-led shopper (COOLHUNTER_AGENT_ENABLED); None runs the routed graph
    agent: ShopperAgent | None = None

    @property
    def searching(self) -> bool:
        return self.catalog_enabled and self.find_products is not None


class TurnResult(BaseModel):
    """What the shopper answers: text, and the data parts for the chat app."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    parts: tuple[DataPart, ...] = ()


class TurnInput(TypedDict):
    user_key: str
    # the Clerk user id the selfie's upload path carries
    owner: str
    conversation_id: str
    text: str
    # the pathname of an uploaded image, in Blob
    selfie: str | None
    now: datetime
    user_message_id: str
    # the id the reply is stored under, which the chat app streams it with
    reply_message_id: str


class TurnOutput(TypedDict):
    reply: str
    parts: list[DataPart]


class TurnState(TurnInput, total=False):
    study_step: StudyStep | None
    # a budget waits for its currency
    currency_pending: bool
    # the classifier took the message as the answer to the currency question
    currency_answer: bool
    last_reply: str | None
    intent: Intent | None
    # the intent the study read from a text reply to its step, if it asked
    study_choice: str | None
    route: Route | None
    reply: str
    parts: list[DataPart]
    # "delete everything?" was asked: it is dropped unless answered yes
    forget_asked: bool
    # ... and still waits for its answer, in this conversation
    forget_awaits: bool
    # the classifier's clear yes (True) or no (False) to "delete everything?"
    forget_answer: bool | None
    # "forget me" deleted the conversation: the reply is not stored
    forgotten: bool
    # the conversation's newest catalog search, from its data-products part
    last_search: LastSearch | None
    # what the user typed in this conversation's earlier messages
    user_texts: tuple[str, ...]


Ctx = Runtime[ShopperDeps]


def _part(name: str, **data: JsonValue) -> DataPart:
    return {"type": f"data-{name}", "data": data}


def _profile_part(profile: Profile) -> DataPart:
    return _part("profile", summary=profile.summary())


def last_search(messages: Sequence[ConversationMessage]) -> LastSearch | None:
    """The search the newest data-products part holds; None with no such part.

    A part that no longer reads as a search is skipped for the one before it.
    """
    for message in reversed(messages):
        for part in reversed(message.parts):
            if part.get("type") != "data-products":
                continue
            search = read_search(part.get("data"))
            if search is not None:
                return search
    return None


# the longest title a search reference carries
_TITLE_CHARS = 120


def search_title(search: LastSearch, typed: set[str], said: str | None = None) -> str:
    """What a search is called on its reference: the words searched for, before the
    taste terms were added; `said` (the Router's own query) is always fine to show,
    but words that match a message as the user typed it are never quoted back."""
    request = search.request
    words = (request.description if request is not None else "") or search.query
    if words != said and words in typed:
        return SEARCH_WORDS
    return words[:_TITLE_CHARS]


def _products_part(found: Results | NoResults, title: str) -> DataPart:
    return _part("products", **search_record(found, uuid.uuid4().hex, title))


def _applied(filters: CatalogFilters) -> str:
    """The filters beyond the country, as ", in white, in size M, up to 50 USD"."""
    applied: list[str] = []
    if filters.colours:
        applied.append(f"in {' or '.join(filters.colours)}")
    if filters.sizes:
        applied.append(f"in size {' or '.join(filters.sizes)}")
    if filters.gender is not None:
        applied.append(_GENDER_WORDS[filters.gender])
    if filters.max_price is not None:
        price = format(filters.max_price, "f")
        currency = f" {filters.currency}" if filters.currency else ""
        applied.append(f"up to {price}{currency}")
    return "".join(f", {a}" for a in applied)


def _fill(line: str, search: LastSearch, what: str, count: int = 0) -> str:
    """A finder line with its slots filled: never an item's price, shop or title."""
    return line.format(
        count=f"{count} match" if count == 1 else f"{count} matches",
        what=what,
        country=search.filters.country,
        applied=_applied(search.filters),
    )


def _study_parts(turn: StudyTurn) -> list[DataPart]:
    parts = [_part("study", step=turn.step)]
    if turn.season is not None:
        parts.append(
            _part(
                "palette",
                season=str(turn.season),
                colours=list(turn.palette),
                confirmed=turn.step == "confirmed",
            )
        )
    return parts


async def _discard(state: TurnState, runtime: Ctx) -> None:
    selfie = state["selfie"]
    if selfie is not None:
        await runtime.context.inbox.discard(selfie, state["owner"])


def build_shopper_graph() -> CompiledStateGraph[
    TurnState, ShopperDeps, TurnInput, TurnOutput
]:
    async def listen(state: TurnState, runtime: Ctx) -> TurnState:
        deps = runtime.context
        user_key, conversation_id = state["user_key"], state["conversation_id"]
        # Each store call is several round trips to the database, so the four are
        # in flight together: the turn waits for the slowest, not their sum. The
        # history read cannot see the new message as the last assistant reply.
        try:
            async with asyncio.TaskGroup() as group:
                loading = group.create_task(
                    deps.conversations.load_messages(user_key, conversation_id)
                )
                group.create_task(
                    deps.conversations.append_message(
                        user_key,
                        conversation_id,
                        ConversationMessage(
                            id=state["user_message_id"],
                            role="user",
                            text=state["text"],
                            created_at=state["now"],
                        ),
                    )
                )
                studying = group.create_task(deps.studies.load(user_key))
                profiling = group.create_task(deps.profiles.load(user_key))
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        history, study, profile = (
            loading.result(),
            studying.result(),
            profiling.result(),
        )
        last_reply = next(
            (m.text for m in reversed(history) if m.role == "assistant"), None
        )
        return {
            "last_reply": last_reply,
            "study_step": None if study is None else study.step,
            "currency_pending": profile.live_pending_budget(state["now"]) is not None,
            "forget_asked": profile.forget_asked_at is not None,
            "forget_awaits": profile.awaits_forget_answer(
                state["now"], conversation_id
            ),
            "last_search": last_search(history),
            "user_texts": tuple(m.text for m in history if m.role == "user"),
        }

    async def route(state: TurnState, runtime: Ctx) -> TurnState:
        deps = runtime.context
        has_image, step = state["selfie"] is not None, state["study_step"]
        context = IntentContext(
            study_step=step,
            has_image=has_image,
            last_reply=state["last_reply"],
        )

        async def read() -> Intent | None:
            if deps.agent is not None:
                # the agent reads the message itself: no Router call
                return None
            try:
                return await deps.intents.read(state["text"], context)
            except ChatFailed:
                return None

        async def classify() -> str | None:
            # an image is routed by the step alone
            if has_image or (step not in _ASKING and step != "awaiting_selfie"):
                return None
            return await deps.study.classify(state["user_key"], state["text"])

        async def confirm_currency() -> bool:
            # an image is routed by the step alone
            if has_image or not state["currency_pending"]:
                return False
            try:
                result = await deps.classifier.confirm(
                    ASK_CURRENCY, state["text"], instructions=CURRENCY_ANSWER
                )
            except ClassifierFailed:
                # the gateway adapter logged why; the reply reads as not an answer
                return False
            return result is True

        async def confirm_forget() -> bool | None:
            # an image never answers "delete everything?"
            if has_image or not state["forget_awaits"]:
                return None
            try:
                return await deps.classifier.confirm(CONFIRM_FORGET, state["text"])
            except ClassifierFailed:
                # the gateway adapter logged why; nothing is deleted
                return None

        try:
            # a failure in one call cancels the others
            async with asyncio.TaskGroup() as group:
                reading = group.create_task(read())
                classifying = group.create_task(classify())
                confirming = group.create_task(confirm_currency())
                answering = group.create_task(confirm_forget())
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        intent, study_choice = reading.result(), classifying.result()
        forget_answer = answering.result()
        if state["forget_asked"] and forget_answer is not True:
            # anything but a clear yes drops the request (a yes deletes it all)
            await deps.profiles.mutate(
                state["user_key"], lambda latest: latest.drop_forget_request()
            )
        if forget_answer is not None:
            # the answer to "delete everything?" decides the turn
            return {"intent": intent, "forget_answer": forget_answer, "route": "forget"}
        if intent is None and deps.agent is None:
            if has_image:
                await _discard(state, runtime)
            reply = deps.phrases.say(NOT_UNDERSTOOD)
            return {"intent": None, "route": None, "reply": reply}
        currency_answer = confirming.result()
        return {
            "intent": intent,
            "study_choice": study_choice,
            "currency_answer": currency_answer,
            "route": choose_route(
                intent,
                step,
                has_image,
                currency_answer,
                study_choice,
                catalog=deps.searching,
                agent=deps.agent is not None,
            ),
        }

    def after_route(state: TurnState) -> str:
        return state["route"] or "respond"

    async def colorist(state: TurnState, runtime: Ctx) -> TurnState:
        deps = runtime.context
        user_key, step = state["user_key"], state["study_step"]
        selfie = state["selfie"]
        if selfie is not None:
            turn = await deps.study.selfie(user_key, selfie, state["owner"])
        elif step is None:
            turn = await deps.study.begin(user_key, state["text"])
        else:
            turn = await deps.study.answer(user_key, state.get("study_choice"))
        parts = _study_parts(turn)
        if turn.step == "confirmed":
            parts.append(_profile_part(await deps.profiles.load(user_key)))
        return {"reply": turn.text, "parts": parts}

    async def stylist(state: TurnState, runtime: Ctx) -> TurnState:
        intent = state["intent"]
        assert intent is not None
        result = await runtime.context.facts(
            state["user_key"],
            state["text"],
            intent,
            currency_answer=state.get("currency_answer", False),
        )
        parts = [_profile_part(result.profile)] if result.changed else []
        return {"reply": result.text, "parts": parts}

    async def finder(state: TurnState, runtime: Ctx) -> TurnState:
        deps, user_key = runtime.context, state["user_key"]
        intent, find = state["intent"], deps.find_products
        assert intent is not None and find is not None
        # loaded here: the route may have just dropped a "delete everything?"
        profile = await deps.profiles.load(user_key)
        try:
            found = await find(intent, profile, state.get("last_search"))
        except UpstreamError as error:
            # the catalog failed: said as busy; logged by kind, never with its data
            _log.warning("catalog_search_failed", error_type=type(error).__name__)
            found = Busy()
        say = deps.phrases.say
        typed = {state["text"], *state.get("user_texts", ())}

        def what(search: LastSearch) -> str:
            # words that match a typed message (the Router read no query) are not echoed
            if search.query == intent.query or search.query not in typed:
                return search.query
            return SEARCH_WORDS

        offer = offer_line(intent.facts)

        def offered(reply: str) -> str:
            # stated facts are offered for saving, never saved here
            return reply if offer is None else f"{reply} {offer}"

        match found:
            case NeedQuery():
                return {"reply": say(ASK_WHAT)}
            case NeedCountry():
                await deps.profiles.mutate(
                    user_key, lambda latest: latest.ask_country(state["now"])
                )
                return {"reply": offered(say(ASK_COUNTRY))}
            case NeedCurrency():
                return {"reply": say(ASK_CURRENCY)}
            case Busy():
                return {"reply": say(CATALOG_BUSY)}
            case Exhausted():
                line = say(EXHAUSTED)
                return {"reply": _fill(line, found.search, what(found.search))}
            case NoResults():
                title = search_title(found.search, typed, intent.query)
                filtered = _applied(found.search.filters)
                if found.excluded_only:
                    line = say(NONE_MATCHED_EXCLUSIONS)
                else:
                    line = say(NONE_FOUND if filtered else NONE_FOUND_PLAIN)
                reply = _fill(line, found.search, what(found.search))
                return {
                    "reply": offered(reply),
                    "parts": [_products_part(found, title)],
                }
            case Results():
                title = search_title(found.search, typed, intent.query)
                line = say(FOUND_FRESH if found.fresh_restart else FOUND)
                reply = _fill(line, found.search, what(found.search), len(found.items))
                return {
                    "reply": offered(reply),
                    "parts": [_products_part(found, title)],
                }

    async def agent(state: TurnState, runtime: Ctx) -> TurnState:
        shopper = runtime.context.agent
        assert shopper is not None
        done = await shopper.turn(
            state["user_key"],
            state["text"],
            state["now"],
            state.get("last_search"),
            state["conversation_id"],
        )
        parts: list[DataPart] = []
        if done.study is not None:
            parts.extend(_study_parts(done.study))
        typed = {state["text"], *state.get("user_texts", ())}
        parts.extend(
            _products_part(found, search_title(found.search, typed))
            for found in done.searches
        )
        if done.profile is not None:
            parts.append(_profile_part(done.profile))
        return {"reply": done.text, "parts": parts}

    async def coming_soon(state: TurnState, runtime: Ctx) -> TurnState:
        if state["selfie"] is not None:
            # no study awaits it: deleted at once, never read (ADR 0008)
            await _discard(state, runtime)
            return {"reply": runtime.context.phrases.say(OUTFIT_PHOTO_SOON)}
        intent = state["intent"]
        offer = None if intent is None else offer_line(intent.facts)
        line = COMING_SOON if runtime.context.searching else SEARCH_SOON
        soon = runtime.context.phrases.say(line)
        return {"reply": soon if offer is None else f"{soon} {offer}"}

    async def forget(state: TurnState, runtime: Ctx) -> TurnState:
        deps, user_key = runtime.context, state["user_key"]
        match state.get("forget_answer"):
            case True:
                text = await deps.forget_me(user_key, state["owner"])
                return {
                    "reply": deps.phrases.say(text),
                    "parts": [_part("profile", summary="", forgotten=True)],
                    "forgotten": True,
                }
            case False:
                return {"reply": deps.phrases.say(NOTHING_DELETED)}
            case None:
                pass
        intent = state["intent"]
        # named facts win: forgetting one fact never wipes the account. Every kind
        # named is how the Router reads "forget me", so that one asks first. With no
        # Router (the agent) the study's own "forget" label asks first.
        named = None if intent is None else intent.facts
        if (
            named is not None
            and (named.forget or named.forget_sizes)
            and not _FORGET_ALL_KINDS <= set(named.forget)
        ):
            return await stylist(state, runtime)
        await deps.profiles.mutate(
            user_key,
            lambda latest: latest.ask_to_forget(state["now"], state["conversation_id"]),
        )
        return {"reply": deps.phrases.say(CONFIRM_FORGET)}

    async def help_(state: TurnState, runtime: Ctx) -> TurnState:
        line = HELP if runtime.context.searching else HELP_BEFORE_SEARCH
        return {"reply": runtime.context.phrases.say(line)}

    async def respond(state: TurnState, runtime: Ctx) -> TurnState:
        parts = state.get("parts", [])
        if not state.get("forgotten", False):
            await runtime.context.conversations.append_message(
                state["user_key"],
                state["conversation_id"],
                ConversationMessage(
                    id=state["reply_message_id"],
                    role="assistant",
                    text=state["reply"],
                    parts=tuple(parts),
                    created_at=state["now"],
                ),
            )
        return {"parts": parts}

    graph = StateGraph(
        TurnState,
        context_schema=ShopperDeps,
        input_schema=TurnInput,
        output_schema=TurnOutput,
    )
    graph.add_node("listen", listen)
    graph.add_node("route", route)
    graph.add_node("colorist", colorist)
    graph.add_node("stylist", stylist)
    graph.add_node("finder", finder)
    graph.add_node("coming_soon", coming_soon)
    graph.add_node("forget", forget)
    graph.add_node("help", help_)
    graph.add_node("agent", agent)
    graph.add_node("respond", respond)
    graph.add_edge(START, "listen")
    graph.add_edge("listen", "route")
    graph.add_conditional_edges(
        "route",
        after_route,
        [
            "colorist",
            "stylist",
            "finder",
            "coming_soon",
            "forget",
            "help",
            "agent",
            "respond",
        ],
    )
    for node in (
        "colorist",
        "stylist",
        "finder",
        "coming_soon",
        "forget",
        "help",
        "agent",
    ):
        graph.add_edge(node, "respond")
    graph.add_edge("respond", END)
    return graph.compile()


# one span per turn, as the OpenTelemetry GenAI conventions name an agent run (the
# Logfire Agents page lists these); a no-op unless telemetry is set up
AGENT_NAME = "coolhunter-shopper"
_tracer = trace.get_tracer(__name__)


async def run_turn(
    graph: CompiledStateGraph[TurnState, ShopperDeps, TurnInput, TurnOutput],
    deps: ShopperDeps,
    *,
    user_key: str,
    owner: str,
    conversation_id: str,
    text: str,
    selfie: str | None = None,
    now: datetime,
    user_message_id: str | None = None,
    reply_message_id: str | None = None,
) -> TurnResult:
    """Run one turn. Raises ConversationNotFound and whatever the stores raise."""
    version = getattr(deps.agent, "prompt_version", None)
    with (
        _tracer.start_as_current_span(
            f"invoke_agent {AGENT_NAME}",
            attributes={
                "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": AGENT_NAME,
                **(
                    {}
                    if version is None
                    else {
                        "coolhunter.prompt.name": PROMPT_NAME,
                        "coolhunter.prompt.version": version,
                    }
                ),
            },
        ) as span,
        turn_cost.counting() as spent,
        turn_cost.noting_models() as answered,
    ):
        try:
            out = await graph.ainvoke(
                TurnInput(
                    user_key=user_key,
                    owner=owner,
                    conversation_id=conversation_id,
                    text=text,
                    selfie=selfie,
                    now=now,
                    user_message_id=user_message_id or uuid.uuid4().hex,
                    reply_message_id=reply_message_id or uuid.uuid4().hex,
                ),
                context=deps,
            )
        finally:
            # what the turn's model calls cost on AI Gateway, failed turns included
            span.set_attribute("operation.cost", spent())
            # the chat models that answered: luna here means deepseek failed (ADR 0016)
            span.set_attribute("coolhunter.chat_models", answered())
    return TurnResult(text=out["reply"], parts=tuple(out["parts"]))
