"""The model-led shopper: one model, a few tools, one conversation per person (ADR 0016).

A LangGraph with a model node and a tools node in a loop, compiled with the Postgres
checkpointer, the thread being the person's user_key, so the conversation outlives
the app's restarts and is one conversation per person. What lasts is held in two
fields: the real turns (the person's words and the shopper's replies, never tool
traffic or notes) and a summary of the older ones. The profile, the hunts and the
study step are not history: they are read from their stores and rebuilt into the
memory section and the state note before every model call. One more thing lasts in
the thread: the garment search in progress in each conversation (its request, the
search it last ran, the one question the app chose and the questions declined),
keyed by conversation id and stamped, so a reply such as "Canada" resumes it even
after the history was summarised. It is dropped after the retention (at the next
turn, and by the daily purge through `expire_pending`) and with the whole thread by
"forget me". With the fragrance tools on, the thread also keeps, under its own key
and with the same retention, which fragrance cold-start questions each
conversation's fragrance task has asked, so none is asked twice and at most two are.

The tools wrap the app's use cases. The model sees counts and states, never a
listing, price or shop: cards are built from the search's results by the entrypoint
(ADR 0017). A fact it proposes for the profile is saved only with a literal span of
the person's latest message (`profile_enrichment.unsupported`), and saving resumes
the pending search in the same tool call. "Forget me", the selfie and the study's own questions stay code gates
outside this graph.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, TypedDict

import structlog
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, JsonValue, ValidationError

from coolhunter_api.application.agent_context import (
    FRAGRANCE_QUESTIONS,
    OPENING,
    Turn,
    compact,
    fragrance_context,
    memory_section,
    pending_note,
    question_words,
    render_context,
    render_summary,
    style_context,
)
from coolhunter_api.application.find_products import (
    Busy,
    Exhausted,
    FindProducts,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    NoResults,
    Results,
    garment_words,
)
from coolhunter_api.application.fragrance_advisor import (
    CallBudget,
    CallBudgetSpent,
    FragranceAdvisor,
    FragranceAnswer,
    FragranceInspection,
    FragranceRequest,
    InspectedFragrance,
    NeedsAFragrance,
    Question,
)
from coolhunter_api.application.fragrance_part import compare_part, results_part
from coolhunter_api.application.ports import (
    Clock,
    HuntNotFound,
    HuntStore,
    ProfileStore,
    ShopperReply,
    StatedFacts,
)
from coolhunter_api.application.profile_enrichment import (
    FactKind,
    PendingGarmentSearch,
    ProfileFactBatch,
    ProfileGap,
    StatedEvidence,
    apply_confirmed_batch,
    names_someone_else,
    next_gap,
    one_fact_batch,
    refined_request,
    unsupported,
    waiting_amount,
)
from coolhunter_api.application.scent_evidence import (
    Refused,
    ScentInput,
    StatedScents,
    check_stated_scents,
    not_notes,
)
from coolhunter_api.application.search_checks import colour_clash, over_budget_count
from coolhunter_api.domain.catalog import GarmentRequest
from coolhunter_api.domain.fragrance import (
    FragranceComparison,
    FragranceGender,
    FragranceOccasion,
    FragranceProfile,
    FragranceRef,
    FragranceSeason,
    FragranceSteer,
)
from coolhunter_api.domain.hunt import HuntRejected
from coolhunter_api.domain.profile import Profile
from coolhunter_api.infrastructure.llm_guard import content_text, invoke_retrying
from coolhunter_api.platform.errors import (
    ChatFailed,
    FragranceQueryRejected,
    UpstreamError,
)

_log = structlog.get_logger(__name__)

PROMPT_NAME = "shopper-agent"


def prompt_version(prompt: str) -> str:
    """A short hash of the prompt text: the version a trace names until the prompt
    is versioned in Logfire."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


PROMPT_FILE = Path(__file__).resolve().parents[1] / "application" / "agent_prompt.txt"
# appended to the prompt only when the fragrance tools are on, so with them off
# the prompt and its version are what they were
FRAGRANCE_PROMPT_FILE = PROMPT_FILE.with_name("agent_prompt_fragrance.txt")
FRAGRANCE_PROMPT = FRAGRANCE_PROMPT_FILE.read_text("utf-8").strip()
# said when no model answered with text (a tool-only or empty answer)
NO_REPLY = "Sorry, I lost my train of thought. Could you say that again?"
SUMMARY_ASK = (
    "Summarise this earlier conversation between a personal shopper and one person "
    "in at most 120 words: what they are shopping for, what they decided and what "
    "they asked to be left alone. No sizes, budgets or colour season: those are "
    "kept elsewhere. Plain text only."
)


# a pending search not touched for this long is dropped
PENDING_RETENTION = timedelta(days=30)
# the most reasons the model is told about, most common first
_EVIDENCE_REASONS = 3


@dataclass(slots=True)
class TurnContext:
    """What one turn's tools need, and what they leave behind for the entrypoint."""

    user_key: str
    now: datetime
    last_search: Any | None = None
    searches: list[Any] = field(default_factory=list)
    profile: Profile | None = None
    conversation_id: str = ""
    study: Any | None = None
    # the person's message: the only place a saved fact's evidence may come from
    text: str = ""
    # this conversation's garment search in progress, and the question it had
    # waiting when the turn began
    pending: PendingGarmentSearch | None = None
    pending_changed: bool = False
    asked: ProfileGap | None = None
    # the gap fields this turn saved or stated for the search
    answered: set[str] = field(default_factory=set)
    # a new garment task replaced the one the turn began with
    replaced: bool = False
    # this turn searched, or asked to search, for someone else: nothing personal
    # is saved in it, whatever order the calls come in
    for_someone_else: bool = False
    # the fragrance provider calls left this turn, shared by every fragrance tool
    fragrance_calls: CallBudget = field(default_factory=CallBudget)
    # the cold-start questions this conversation's fragrance task has asked, as
    # the turn began (what each find this turn passes on, so a turn never asks a
    # second question before the person could answer the first) and now
    fragrance_asked_before: tuple[Question, ...] = ()
    fragrance_asked: tuple[Question, ...] = ()
    # whom this conversation's fragrance task is for: a gift's lasts across
    # turns, so a scent said the turn after a gift question is not saved
    fragrance_scope: Literal["self", "other"] = "self"
    fragrance_changed: bool = False
    # the `data-fragrances` parts this turn's finds and compares left, for the reply
    fragrance_parts: list[dict[str, JsonValue]] = field(default_factory=list)


class AgentState(TypedDict, total=False):
    # kept between turns, by the checkpointer
    turns: list[dict[str, str]]
    summary: str | None
    # conversation id -> {"at": ISO time, "search": PendingGarmentSearch as JSON}
    pending: dict[str, dict[str, Any]]
    # conversation id -> {"at": ISO time, "asked": the fragrance questions asked,
    # "scope": self or other (missing reads as self)}; absent from a thread
    # written before it, and only fragrance calls touch it
    fragrance_pending: dict[str, dict[str, Any]]
    # this turn's
    text: str
    scratch: list[BaseMessage]
    system: str
    context_note: str
    summary_note: str | None
    calls: int
    rounds: int
    reply: str


Ctx = Runtime[TurnContext]


# What the model reads about each tool. The evals' stub tools use the same words,
# so a model is scored on the descriptions the shopper really sends.
TOOL_DESCRIPTIONS: Mapping[str, str] = {
    "save_profile_facts": (
        "Save facts the person stated about themselves, all at once, or apply facts "
        "that are only for this search. Each fact, and each removal, needs its "
        "`evidence`: the field and the exact words of the person's latest message it "
        "comes from (literal_text, copied, not paraphrased); a fact without them is "
        "refused. `scope` self saves to their profile: an answer to the app's question,"
        ' or a clear first-person general statement ("I prefer black"). scope search '
        "changes only the search in progress (a gift, a one-off, a trip) and saves "
        "nothing. In `facts`, a size needs its garment class: one of bag, belt, "
        "footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear or "
        "scarf/tie; a country is the two-letter code they ship to, and a new country "
        "brings its usual currency as a default they can change; a budget is a "
        "max_price with its currency, or without one when they named none: it then "
        "waits, and the currency they name next, saved as currency, completes it. "
        "Never the colour season, and nothing to forget. When a garment search is in "
        "progress it runs again at once with the new facts and you get its result under `search`, with "
        "at most one next_question to ask. You get saved false and an error when "
        "nothing was saved: unsupported with the fields whose words were missing or did"
        " not state the value (when their message has those words, send them once "
        "more; else say it was not saved), or for_someone_else. Never say it was saved"
        " then. whose_unclear means "
        "their message speaks of someone else: ask whether it is about them, or use "
        "scope search."
    ),
    "save_profile_fact": (
        "Save one profile fact the person stated; save_profile_facts saves one or "
        "several at once. kind size:"
        " value is the size, garment its class, exactly one of bag, belt, footwear, "
        "outer, dress, sunglasses, pants, top, shorts, skirt, headwear or scarf/tie. "
        "kind budget: value is the maximum amount, currency its ISO 4217 code, and "
        "evidence the words of their latest message, not an earlier one, that state "
        'both ("80 euros"). kind '
        "match: value is exact or style. kind country: value is the two-letter code. "
        "kind measurement: garment is height, chest, waist, hips or inseam and value "
        "the number in centimetres. kind gender: value is female, male or non-binary, "
        "only the person's own, never for a gift or someone else. kind currency: value "
        "is the ISO 4217 code they want prices in. evidence: the exact words of their "
        "latest message the fact comes from, when the value itself is not among them "
        '("Canada" for CA). A letter size (M) and a number size (42) of one class are '
        "both kept. The result is save_profile_facts'."
    ),
    "run_study_step": (
        "Start the colour study when the person asks for it; its questions and the "
        "selfie are handled by the app itself."
    ),
    "request_forget": (
        "Ask whether to delete everything about the person, when they ask to be "
        "forgotten, deleted or wiped. This deletes nothing: reply with one short "
        "question asking them to confirm, and stop. The app deletes only on their next "
        "message, when it reads a clear yes."
    ),
    "add_hunt": ("Add a hunt to the person's list, after they asked or agreed."),
    "close_hunt": ("Close a hunt."),
    "record_yes": (
        "Record that the person said yes to a colour or budget clash, for one piece or "
        "search of a hunt."
    ),
    "search_garment": (
        "Search shopping listings for one garment described in words; pass the colour "
        "asked for in `colour` too, and the garment's class in `garment_class` (one of "
        "bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, "
        "headwear or scarf/tie) so their saved size for it is used. Pass only what the "
        "person said for this search: `size`, "
        "`country` (a two-letter code they ship to), `currency` and `max_price`"
        " (a three-letter code and the amount of a price cap; a cap needs its "
        "currency), and `for_someone_else` when it is for another person, so none of "
        "the person's own size or budget is used. The app shows the results"
        " as cards by itself. You get how many were found, over_budget_count (how many "
        "cost more than the person's budget, null when unknown), colour_clash (true "
        "when the colour asked is outside their colour season's palette, null when "
        "unknown), evidence (the app's match reasons and how many results each backs) "
        "and next_question: the one detail the app wants asked next, or null (then ask "
        "nothing about their profile). When nothing is found you get a reason: "
        "needs_country (ask next_question; when they answer, save it with "
        "save_profile_facts, which runs this search again by itself), needs_description"
        " (ask what they want), no_results (say nothing matched and offer to change the"
        " search), no_more (nothing further to show), busy (the shops did not answer: "
        "say so once and offer to try again), search_unavailable (search is switched off: say so "
        "plainly, do not retry), needs_currency (a price cap came without a currency: "
        "ask which one, then run the same search again)."
    ),
    "find_fragrances": (
        "Find fragrances in the 10ML fragrance index. mode recommend: picks for the "
        "person's taste; search: by `description` words and notes; similar: like the "
        "fragrance named in like_name (with like_house when they said it); "
        "alternatives: other options to that one. Pass only what the person said: "
        "liked_notes and avoided_notes (at most 8 each, a note each), occasion, "
        "season, audience (men, women or unisex), steer for similar, and "
        "for_someone_else for a gift or another person, so their own taste is not "
        "used. The person's saved taste is applied automatically; pass occasion "
        "only when they name one now. You get a status, `say` (how to present it: follow it), taste_used, "
        "generic, relaxed, nothing_matched and fragrances: one compact line each (id,"
        " name, house, concentration, family, up to five notes, projection, our "
        "reasons and fit). Explain a pick only from its reasons. Statuses: results, "
        "needs_question (ask only the one `question`), fragrance_free, not_in_index, "
        "other_version, unavailable, too_many_terms (ask them to narrow it), "
        "needs_a_fragrance (ask which fragrance they mean), budget_spent (no more "
        "lookups this turn: say you will look again with their next message)."
    ),
    "save_scents": (
        "Save scent notes the person states about their own taste, at once, to "
        "their My Fragrance: `liked` and `avoided`, at most 8 each, one note each "
        "(vanilla, oud), with scent_class one of the 11 classes when you can tell. "
        "`evidence`: the exact words of their latest message that name every note, "
        "copied in their own words, at most 200 characters. Never for someone else "
        "or a gift (for_someone_else saves nothing), never a perfume's name, a mood "
        "or an occasion. You get saved true with the notes saved in liked and "
        "avoided: say what was saved. Or saved false and an error; Never say it was "
        "saved then: quiz_on_file (their fragrance quiz is on file: use the notes "
        "for this search only and point them to My Fragrance), for_someone_else, "
        "whose_unclear (their message speaks of someone else: ask whether these are "
        "their own), unsupported (the notes at those places of liked and avoided "
        "were not in the evidence: send their own words once more, else say it was "
        "not saved), too_many, not_a_note (the values at those places are phrases, "
        "not notes: send each note on its own, such as tonka bean), conflict (a note "
        "both liked and avoided: ask which), nothing_to_save."
    ),
    "inspect_fragrances": (
        "Look up fragrances the person names, at most four, and compare them with "
        "compare true. `names` as they said them (with the concentration when they "
        "gave one), `houses` the house of each in the same order, when said, and "
        "`ids` for fragrances an earlier result listed (its id). Always "
        "allowed, whatever their taste. You get a status, `say` (follow it) and for "
        "each fragrance its status (found, assumed_concentration, other_version, "
        "not_in_index, not_looked_up), its compact line, the conflicts with their "
        "saved taste and in_comparison; with compare, the shared and unique notes."
    ),
}


# tools whose arguments are checked by a model of their own: an argument it does
# not know is bad input, never silently dropped
TOOL_ARGS: Mapping[str, type[BaseModel]] = {"save_profile_facts": ProfileFactBatch}


class ShopperTools:
    """The tools of one turn, over the app's stores and use cases."""

    def __init__(
        self,
        profiles: ProfileStore,
        hunts: HuntStore,
        find_products: FindProducts | None,
        study_begin: Callable[[str, str], Any] | None = None,
        fragrance: FragranceAdvisor | None = None,
    ) -> None:
        self._profiles = profiles
        self._hunts = hunts
        self._find = find_products
        self._study_begin = study_begin
        # None while the fragrance tools are off: one switch for all of them
        self._fragrance = fragrance

    @property
    def can_search(self) -> bool:
        return self._find is not None

    @property
    def has_fragrance(self) -> bool:
        return self._fragrance is not None

    def build(self, ctx: TurnContext) -> list[BaseTool]:
        profiles, hunts = self._profiles, self._hunts

        async def save_profile_facts(
            facts: StatedFacts | None = None,
            scope: Literal["self", "search"] = "self",
            evidence: list[StatedEvidence] | None = None,
        ) -> dict[str, Any]:
            # flat, not one `batch` argument: models put scope and evidence beside
            # a wrapper as often as inside it, and what sat beside it was dropped
            batch = ProfileFactBatch(
                facts=facts or StatedFacts(),
                scope=scope,
                evidence=tuple(evidence or ()),
            )
            return await self._save(ctx, batch)

        async def save_profile_fact(
            kind: FactKind,
            value: str,
            garment: str | None = None,
            currency: str | None = None,
            evidence: str | None = None,
        ) -> dict[str, Any]:
            batch = one_fact_batch(kind, value, garment, currency, evidence)
            return await self._save(ctx, batch)

        async def run_study_step(answer: str) -> dict[str, Any]:
            if self._study_begin is None:
                return {"started": False, "reason": "unavailable"}
            turn = await self._study_begin(ctx.user_key, answer)
            ctx.study = turn
            return {"started": True, "next": turn.text}

        async def request_forget() -> dict[str, Any]:
            await profiles.mutate(
                ctx.user_key,
                lambda latest: latest.ask_to_forget(ctx.now, ctx.conversation_id),
            )
            return {"asked": True}

        async def add_hunt(text: str) -> dict[str, Any]:
            hunt = await hunts.add(ctx.user_key, text, ctx.now)
            return {"id": hunt.id, "text": hunt.text}

        async def close_hunt(id: int) -> dict[str, Any]:
            await hunts.close(ctx.user_key, id)
            return {"closed": id}

        async def record_yes(
            hunt: int, piece: str, what: Literal["colour", "budget"]
        ) -> dict[str, Any]:
            done = await hunts.acknowledge(ctx.user_key, hunt, piece, what)
            return {"hunt": hunt, "recorded": done.acks[-1] if done.acks else None}

        async def search_garment(
            description: str,
            colour: str | None = None,
            garment_class: str | None = None,
            more: bool = False,
            size: str | None = None,
            country: str | None = None,
            currency: str | None = None,
            max_price: float | None = None,
            for_someone_else: bool = False,
        ) -> dict[str, Any]:
            if self._find is None:
                return {"found": False, "reason": "search_unavailable"}
            profile = await profiles.load(ctx.user_key)
            try:
                words = description.strip() or garment_words(colour, "", garment_class)
                last = ctx.last_search or (ctx.pending.last if ctx.pending else None)
                if not words and not (more and last is not None):
                    return {"found": False, "reason": "needs_description"}
                request = GarmentRequest(
                    description=words,
                    garment_class=garment_class,
                    colour=colour,
                    sizes=() if size is None else (size,),
                    country=None if country is None else country.strip().upper(),
                    currency=None if currency is None else currency.strip().upper(),
                    max_price=None if max_price is None else Decimal(str(max_price)),
                    scope="other" if for_someone_else else "self",
                    more=more,
                )
            except ValidationError as invalid:
                # the reason names the field that failed, so the model re-asks that
                fields = {str(e["loc"][0]) for e in invalid.errors() if e["loc"]}
                for name, reason in (
                    ("country", "needs_country"),
                    ("currency", "needs_currency"),
                ):
                    if name in fields:
                        return {"found": False, "reason": reason}
                return {"found": False, "reason": "needs_description"}
            if for_someone_else:
                ctx.for_someone_else = True
            self._track(ctx, request)
            return await self._search(ctx, request, profile, last if more else None)

        functions: list[Callable[..., Any]] = [
            save_profile_facts,
            save_profile_fact,
            run_study_step,
            request_forget,
            add_hunt,
            close_hunt,
            record_yes,
            search_garment,
        ]
        if self._fragrance is not None:
            functions.extend(self._fragrance_tools(ctx, self._fragrance))
        return [
            StructuredTool.from_function(
                coroutine=function,
                name=function.__name__,
                description=TOOL_DESCRIPTIONS[function.__name__],
                args_schema=TOOL_ARGS.get(function.__name__),
            )
            for function in functions
        ]

    # --- fragrance (behind `fragrance_tools_enabled`)

    def _fragrance_tools(
        self, ctx: TurnContext, advisor: FragranceAdvisor
    ) -> list[Callable[..., Any]]:
        profiles = self._profiles

        async def find_fragrances(
            mode: Literal["recommend", "search", "similar", "alternatives"],
            description: str | None = None,
            liked_notes: list[str] | None = None,
            avoided_notes: list[str] | None = None,
            occasion: FragranceOccasion | None = None,
            season: FragranceSeason | None = None,
            audience: FragranceGender | None = None,
            like_name: str | None = None,
            like_house: str | None = None,
            steer: FragranceSteer | None = None,
            for_someone_else: bool = False,
        ) -> dict[str, Any]:
            if for_someone_else:
                ctx.for_someone_else = True
            phrases = notes_refused(liked_notes, avoided_notes)
            if phrases is not None:
                return phrases
            scope: Literal["self", "other"] = "other" if for_someone_else else "self"
            if scope != ctx.fragrance_scope:
                # a request for someone else is another task than one's own:
                # the questions asked for the other do not count
                ctx.fragrance_scope = scope
                ctx.fragrance_asked = ctx.fragrance_asked_before = ()
                ctx.fragrance_changed = True
            try:
                request = fragrance_request(
                    mode=mode,
                    description=description,
                    liked_notes=liked_notes,
                    avoided_notes=avoided_notes,
                    occasion=occasion,
                    season=season,
                    audience=audience,
                    like_name=like_name,
                    like_house=like_house,
                    steer=steer,
                    for_someone_else=for_someone_else,
                    # the questions asked before this turn, so a question asked
                    # this turn is asked again rather than followed by the next
                    asked=ctx.fragrance_asked_before,
                )
            except ValidationError as invalid:
                return bad_input(invalid)
            profile = await profiles.load(ctx.user_key)
            payload, answer = await advised(
                advisor, request, profile, ctx.fragrance_calls
            )
            if answer is not None:
                asked = asked_after(ctx.fragrance_asked, answer)
                if asked != ctx.fragrance_asked:
                    ctx.fragrance_asked = asked
                    ctx.fragrance_changed = True
                shown = results_part(answer, request, search_id="")
                if shown is not None:
                    ctx.fragrance_parts.append(shown)
            return payload

        async def inspect_fragrances(
            names: list[str] | None = None,
            houses: list[str | None] | None = None,
            ids: list[str] | None = None,
            compare: bool = False,
        ) -> dict[str, Any]:
            refs = named_refs(names, houses, ids)
            if len(refs) > _MOST_INSPECTED:
                return fragrance_refusal("too_many_terms")
            if not refs:
                return fragrance_refusal("needs_a_fragrance")
            profile = await profiles.load(ctx.user_key)
            payload, items = await inspected(
                advisor, refs, compare, profile, ctx.fragrance_calls
            )
            if compare:
                together = compare_part(items, search_id="")
                if together is not None:
                    ctx.fragrance_parts.append(together)
            return payload

        async def save_scents(
            evidence: str,
            liked: list[ScentInput] | None = None,
            avoided: list[ScentInput] | None = None,
            for_someone_else: bool = False,
        ) -> dict[str, Any]:
            if for_someone_else:
                ctx.for_someone_else = True
            current = await profiles.load(ctx.user_key)
            checked = check_stated_scents(
                list(liked or ()),
                list(avoided or ()),
                evidence,
                ctx.text,
                # this turn's gift, or this conversation's fragrance task's
                for_someone_else=ctx.for_someone_else or ctx.fragrance_scope == "other",
                quiz_on_file=current.fragrance is not None,
            )
            if isinstance(checked, Refused):
                return scents_refused(
                    checked,
                    gift_scope=not ctx.for_someone_else
                    and ctx.fragrance_scope == "other",
                )
            outcome: dict[str, bool] = {}

            def apply(latest: Profile) -> Profile:
                # the latest stored profile: a quiz saved meanwhile still wins
                if latest.fragrance is not None:
                    outcome["quiz"] = True
                    return latest
                changed = latest.with_scents(
                    liked_add=checked.liked,
                    avoided_add=checked.avoided,
                    now=ctx.now,
                )
                outcome["changed"] = changed is not latest
                return changed

            latest = await profiles.mutate(ctx.user_key, apply)
            if outcome.get("quiz"):
                return scents_refused(Refused("quiz_on_file"))
            ctx.profile = latest
            return scents_saved(checked, changed=outcome["changed"])

        return [find_fragrances, inspect_fragrances, save_scents]

    # --- the garment task in progress

    @staticmethod
    def _track(ctx: TurnContext, request: GarmentRequest) -> None:
        """Keep the pending search up to date with a search the model asked for: a
        different garment starts a new task (its declined questions forgotten); the
        same one keeps them. "More" continues whatever is pending."""
        pending = ctx.pending
        if request.more:
            return
        same = pending is not None and _same_task(pending.request, request)
        if not same:
            ctx.replaced = pending is not None
        suppressed = pending.suppressed if pending is not None and same else frozenset()
        if pending is not None and same and request.description == "":
            request = request.model_copy(
                update={"description": pending.request.description}
            )
        ctx.pending = PendingGarmentSearch(
            request=request, last=None, question=None, suppressed=suppressed
        )
        ctx.pending_changed = True
        for gap_field, given in (
            ("country", request.country),
            ("size", request.sizes),
            ("colour", request.colour),
            ("currency", request.currency),
        ):
            if given:
                ctx.answered.add(gap_field)

    async def _search(
        self,
        ctx: TurnContext,
        request: GarmentRequest,
        profile: Profile,
        last: Any | None,
    ) -> dict[str, Any]:
        """Run one search and say what came of it, with the app's next question."""
        assert self._find is not None
        try:
            found = await self._find(request, profile, last)
        except UpstreamError as error:
            _log.warning("catalog_search_failed", error_type=type(error).__name__)
            return self._with_question(ctx, profile, {"found": False, "reason": "busy"})
        payload: dict[str, Any]
        match found:
            case Results():
                ctx.searches.append(found)
                ctx.last_search = found.search
                self._ran(ctx, found.search)
                payload = {
                    "found": True,
                    "count": len(found.items),
                    "over_budget_count": over_budget_count(found.shown, profile.budget),
                    "colour_clash": colour_clash(request.colour, profile.colour),
                    "evidence": _evidence(found.reasons),
                }
                return self._with_question(ctx, profile, payload, succeeded=True)
            case NoResults():
                ctx.searches.append(found)
                ctx.last_search = found.search
                self._ran(ctx, found.search)
                payload = {"found": False, "reason": "no_results"}
            case NeedCountry():
                payload = {"found": False, "reason": "needs_country"}
            case NeedQuery():
                payload = {"found": False, "reason": "needs_description"}
            case NeedCurrency():
                payload = {"found": False, "reason": "needs_currency"}
            case Exhausted():
                payload = {"found": False, "reason": "no_more"}
            case Busy():
                payload = {"found": False, "reason": "busy"}
        return self._with_question(ctx, profile, payload)

    @staticmethod
    def _ran(ctx: TurnContext, search: Any) -> None:
        if ctx.pending is not None:
            ctx.pending = ctx.pending.model_copy(update={"last": search})
            ctx.pending_changed = True

    @staticmethod
    def _with_question(
        ctx: TurnContext,
        profile: Profile,
        payload: dict[str, Any],
        *,
        succeeded: bool = False,
    ) -> dict[str, Any]:
        """The payload with the one question the app chose for the pending search.

        The question waiting when the turn began and still unanswered is not
        chosen again: the person passed over it."""
        pending = ctx.pending
        if pending is None:
            return payload
        skipped = set(pending.suppressed)
        passed = _passed_over(ctx)
        if passed is not None:
            skipped.add(passed.field)
        gap = next_gap(
            profile,
            pending.model_copy(update={"suppressed": frozenset(skipped)}),
            search_succeeded=succeeded,
            now=ctx.now,
        )
        ctx.pending = pending.model_copy(update={"question": gap})
        ctx.pending_changed = True
        payload["next_question"] = (
            None
            if gap is None
            else {**gap.model_dump(mode="json"), "ask": question_words(gap)}
        )
        return payload

    async def _save(self, ctx: TurnContext, batch: ProfileFactBatch) -> dict[str, Any]:
        pending = ctx.pending
        question = ctx.asked or (pending.question if pending else None)
        personal = batch.scope == "self"
        if personal and (
            ctx.for_someone_else
            or (pending is not None and pending.request.scope == "other")
        ):
            return {"saved": False, "error": "for_someone_else"}
        if personal and names_someone_else(ctx.text):
            # the message speaks of another person: ask whose it is, or keep it to
            # the search with scope search
            return {"saved": False, "error": "whose_unclear"}
        waiting = None
        facts = batch.facts
        if personal and (facts.budget is not None or facts.currency is not None):
            current = await self._profiles.load(ctx.user_key)
            waiting = waiting_amount(current, ctx.now)
        refused = unsupported(batch, ctx.text, question=question, waiting=waiting)
        if refused:
            return unsupported_result(refused)
        result: dict[str, Any] = {"saved": False}
        if batch.scope == "self":
            outcome: dict[str, Any] = {}

            def apply(current: Profile) -> Profile:
                # applied to the latest stored profile, so an edit made meanwhile
                # in My Profile is kept
                changed = apply_confirmed_batch(current, batch, ctx.now)
                outcome["changed"] = changed != current
                outcome["default"] = (
                    changed.currency.code
                    if batch.facts.country is not None
                    and batch.facts.currency is None
                    and current.currency is None
                    and changed.currency is not None
                    else None
                )
                return changed

            latest = await self._profiles.mutate(ctx.user_key, apply)
            ctx.profile = latest
            result = {"saved": True, "changed": outcome["changed"]}
            if outcome["default"] is not None:
                result["currency_default"] = outcome["default"]
        else:
            latest = await self._profiles.load(ctx.user_key)
        ctx.answered |= _gap_fields(batch)
        if pending is not None and self._find is not None:
            request = refined_request(pending.request, batch)
            ctx.pending = pending.model_copy(update={"request": request})
            ctx.pending_changed = True
            # refined: from the first page, with the latest profile
            result["search"] = await self._search(ctx, request, latest, None)
        return result


def _same_task(before: GarmentRequest, now: GarmentRequest) -> bool:
    if now.description == "":
        return True
    return (
        before.description.casefold() == now.description.casefold()
        and before.garment_class == now.garment_class
        and before.scope == now.scope
    )


def _passed_over(ctx: TurnContext) -> ProfileGap | None:
    """The optional question waiting when the turn began, if this turn neither
    answered it nor moved to a new task."""
    asked = ctx.asked
    if asked is None or asked.required or ctx.replaced:
        return None
    return None if asked.field in ctx.answered else asked


def _gap_fields(batch: ProfileFactBatch) -> set[str]:
    facts = batch.facts
    fields = {
        name
        for name, given in (
            ("country", facts.country),
            ("currency", facts.currency),
            ("size", facts.sizes),
            ("budget", facts.budget),
        )
        if given
    }
    return fields


def _evidence(reasons: Sequence[Any]) -> dict[str, int]:
    """How many results each match reason backs, the most common few. The reasons
    are the app's own labels for the person's preferences, never listing text."""
    counted = Counter(reason for match in reasons for reason in match.reasons)
    return dict(counted.most_common(_EVIDENCE_REASONS))


# what to resend when a budget or its currency was refused
MONEY_WORDS = (
    "evidence copied from their latest message, not an earlier one, that states "
    "the amount and its currency together (80 euros, 80 USD); a bare dollars or $ "
    "names no currency: ask which"
)


def unsupported_result(refused: Sequence[str]) -> dict[str, Any]:
    """What a save refused by the evidence check answers."""
    result: dict[str, Any] = {
        "saved": False,
        "error": "unsupported",
        "fields": list(refused),
    }
    if {"budget", "currency"} & set(refused):
        result["resend"] = MONEY_WORDS
    return result


_BAD_INPUT_PROBLEMS = 3


def bad_input(invalid: ValidationError | None = None) -> dict[str, Any]:
    """What a call with arguments its tool rejects gets back: where they went wrong,
    the first few, so the model can send them right once (never the values)."""
    if invalid is None:
        return {"error": "bad_input"}
    problems = [
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in invalid.errors(include_url=False, include_input=False)
    ]
    return {"error": "bad_input", "problems": problems[:_BAD_INPUT_PROBLEMS]}


# --- what the model sees of fragrance results: compact lines, the app's reasons,
# never a link, the provider's own words, a score or a raw reply

_MOST_INSPECTED = 4
_LINE_NOTES = 5
_COMPARED_NOTES = 8
# provider text is data the model reads: kept short
_PROVIDER_TEXT = 80

_PRESENT = (
    "Present each fragrance only from its line and its reasons; never add notes, "
    "projection, price or availability."
)
_FRAGRANCE_SAY: Mapping[str, str] = {
    "fragrance_free": (
        "They prefer fragrance-free, so discovery is off for them: offer no picks "
        "and say why. A fragrance they name can still be looked up."
    ),
    "not_in_index": (
        "10ML does not cover the fragrance they named: say so plainly. It is not an "
        "outage; never offer a lookalike in its place."
    ),
    "other_version": (
        "10ML does not have the version they named. Offer the one listed as another "
        "version to consider, never as the one they asked for."
    ),
    "unavailable": (
        "The fragrance index did not answer: say so once and offer to try again."
    ),
    "too_many_terms": (
        "Too many or too long notes or names: nothing was searched. Ask them to "
        "narrow it down or name fewer."
    ),
    "needs_a_fragrance": (
        "This needs a fragrance by name: ask which one they mean. Nothing was searched."
    ),
    "budget_spent": (
        "No more fragrance lookups this turn: nothing was searched. Tell them you "
        "will look again with their next message."
    ),
}
_SCENTS_SAY: Mapping[str, str] = {
    "for_someone_else": (
        "This is for someone else: nothing is saved. Use the notes for this search "
        "only, with for_someone_else."
    ),
    "whose_unclear": (
        "Their message speaks of someone else: nothing is saved. Ask whether these "
        "scents are their own, or use them for this search only."
    ),
    "quiz_on_file": (
        "Their fragrance quiz is on file, so stated scents are not saved: use these "
        "notes for this search only, and tell them they can change their taste in "
        "My Fragrance."
    ),
    "nothing_to_save": "No note was given: nothing is saved.",
    "too_many": (
        "At most 8 notes in each list: nothing is saved. Ask which matter most."
    ),
    "not_a_note": (
        "The values at the places listed are phrases, not notes: nothing is saved. "
        "Send each note on its own (vanilla, tonka bean), liked and avoided apart."
    ),
    "conflict": (
        "A note was both liked and avoided (the places listed): nothing is saved. "
        "Ask which it is."
    ),
    "unsupported": (
        "The notes at the places listed are not in the evidence: nothing is saved. "
        "Never say it was."
    ),
}
# what to resend when a note was not in the evidence
SCENT_WORDS = (
    "evidence copied in the person's own words from their latest message, at "
    "most 200 characters, naming each note as they said it"
)


# a save refused because this conversation's fragrance task is a gift, kept from
# an earlier turn: the model may not know it, so it is told how to go on
GIFT_SCOPE_SAY = (
    "This conversation's fragrance search is for someone else, so nothing is "
    "saved. Ask whose taste it is; if it is the person's own, run find_fragrances "
    "for themselves first, so the search is theirs, then save."
)


def scents_refused(refused: Refused, *, gift_scope: bool = False) -> dict[str, Any]:
    """What a refused `save_scents` answers: the reason and the places of the
    notes it concerns, never the person's words."""
    result: dict[str, Any] = {"saved": False, "error": refused.reason}
    if refused.reason in ("unsupported", "conflict", "not_a_note"):
        result["liked"] = list(refused.liked)
        result["avoided"] = list(refused.avoided)
    if refused.reason == "unsupported":
        result["resend"] = SCENT_WORDS
    if refused.reason == "for_someone_else":
        if gift_scope:
            result["say"] = GIFT_SCOPE_SAY
        # else as the profile facts' refusal answers it
        return result
    result["say"] = _SCENTS_SAY[refused.reason]
    return result


def scents_saved(stated: StatedScents, *, changed: bool) -> dict[str, Any]:
    """What a saved `save_scents` answers: exactly the notes it kept."""
    return {
        "saved": True,
        "changed": changed,
        "liked": [n.note for n in stated.liked],
        "avoided": [n.note for n in stated.avoided],
        "say": (
            "Saved now: tell them which notes you saved, liked and avoided, and that "
            "they can change them in My Fragrance."
        ),
    }


def notes_refused(
    liked_notes: Sequence[str] | None, avoided_notes: Sequence[str] | None
) -> dict[str, Any] | None:
    """`find_fragrances`' bad input when a liked or avoided value is a phrase
    rather than a note ("really hate patchouli"): its place, never its words, and
    nothing is sent to 10ML. None when every value is a note."""
    problems = [
        f"{name}.{index}: not a note"
        for name, values in (
            ("liked_notes", liked_notes),
            ("avoided_notes", avoided_notes),
        )
        for index in not_notes(list(values or ()))
    ]
    if not problems:
        return None
    return {"error": "bad_input", "problems": problems[:_BAD_INPUT_PROBLEMS]}


def fragrance_request(
    *,
    mode: Literal["recommend", "search", "similar", "alternatives"],
    description: str | None,
    liked_notes: Sequence[str] | None,
    avoided_notes: Sequence[str] | None,
    occasion: FragranceOccasion | None,
    season: FragranceSeason | None,
    audience: FragranceGender | None,
    like_name: str | None,
    like_house: str | None,
    steer: FragranceSteer | None,
    for_someone_else: bool,
    asked: tuple[Question, ...],
) -> FragranceRequest:
    """`find_fragrances`' arguments as the advisor's request. Raises
    ValidationError for arguments it cannot take."""
    return FragranceRequest(
        mode=mode,
        description=_text_or_none(description),
        liked_notes=tuple(liked_notes or ()),
        avoided_notes=tuple(avoided_notes or ()),
        occasion=occasion,
        season=season,
        audience=audience,
        like=_named(like_name, like_house),
        steer=steer,
        scope="other" if for_someone_else else "self",
        asked=asked,
    )


async def advised(
    advisor: FragranceAdvisor,
    request: FragranceRequest,
    profile: Profile,
    budget: CallBudget,
) -> tuple[dict[str, Any], FragranceAnswer | None]:
    """What `find_fragrances` answers the model, and the advisor's answer when
    there was one."""
    try:
        answer = await advisor.advise(request, profile, budget)
    except FragranceQueryRejected:
        return fragrance_refusal("too_many_terms"), None
    except NeedsAFragrance:
        return fragrance_refusal("needs_a_fragrance"), None
    except CallBudgetSpent:
        return fragrance_refusal("budget_spent"), None
    return found_fragrances(answer, for_someone_else=request.scope == "other"), answer


def named_refs(
    names: Sequence[str] | None,
    houses: Sequence[str | None] | None,
    ids: Sequence[str] | None,
) -> list[FragranceRef]:
    """The fragrances `inspect_fragrances` was given: each name with the house
    at its place (a missing one is unknown), then each earlier result's id,
    looked up as itself, never by name."""
    names = list(names or ())
    given = [*(houses or ()), *([None] * len(names))]
    named = (_named(name, given[i]) for i, name in enumerate(names))
    refs = [ref for ref in named if ref is not None]
    refs += [FragranceRef(provider_id=pid.strip()) for pid in ids or () if pid.strip()]
    return refs


async def inspected(
    advisor: FragranceAdvisor,
    refs: list[FragranceRef],
    compare: bool,
    profile: Profile,
    budget: CallBudget,
) -> tuple[dict[str, Any], tuple[InspectedFragrance, ...]]:
    """What `inspect_fragrances` answers the model for these fragrances, and the
    items looked up (none when the request was refused)."""
    try:
        inspection = await advisor.inspect(refs, compare, profile, budget)
    except FragranceQueryRejected:
        return fragrance_refusal("too_many_terms"), ()
    except CallBudgetSpent:
        return fragrance_refusal("budget_spent"), ()
    return inspected_fragrances(inspection), inspection.items


def asked_after(
    asked: tuple[Question, ...], answer: FragranceAnswer
) -> tuple[Question, ...]:
    """The cold-start questions of the fragrance task after a find: a question
    asked is added; results end the task, so none is kept."""
    if answer.status == "needs_question" and answer.question is not None:
        return tuple(dict.fromkeys((*asked, answer.question)))
    if answer.status == "results":
        return ()
    return asked


_INSPECTED_SAY: Mapping[str, str] = {
    "assumed_concentration": (
        "assumed_concentration: they named no version and 10ML chose this one: say "
        "which version you looked at."
    ),
    "other_version": (
        "other_version: 10ML lacks the version they named: offer this one as a "
        "candidate, never as the one they asked for."
    ),
    "not_in_index": (
        "not_in_index: 10ML does not cover it: say so, never as an outage, and "
        "offer no lookalike."
    ),
    "not_looked_up": (
        "not_looked_up: not looked up this time (call limit): offer to look it up next."
    ),
}


def _clip(text: str) -> str:
    return text[:_PROVIDER_TEXT]


def _text_or_none(text: str | None) -> str | None:
    return None if text is None else (text.strip() or None)


def _named(name: str | None, house: str | None) -> FragranceRef | None:
    """A fragrance as the person named it, or None when no name was given."""
    name = _text_or_none(name)
    if name is None:
        return None
    return FragranceRef(name=name, house=_text_or_none(house))


def _line_notes(profile: FragranceProfile) -> list[str]:
    notes = list(profile.key_notes or ())
    if not notes and profile.pyramid is not None:
        pyramid = profile.pyramid
        notes = [*(pyramid.top or ()), *(pyramid.heart or ()), *(pyramid.base or ())]
    return [_clip(note) for note in dict.fromkeys(notes)][:_LINE_NOTES]


def fragrance_line(profile: FragranceProfile, projection: str | None) -> dict[str, Any]:
    """One fragrance as the model sees it: identity, family, a few notes and the
    projection word. Never its link or the provider's description."""
    line: dict[str, Any] = {
        "id": _clip(profile.id),
        "name": _clip(profile.name),
        "house": _clip(profile.house),
    }
    if profile.concentration:
        line["concentration"] = _clip(profile.concentration)
    if profile.family:
        line["family"] = _clip(profile.family)
    line["notes"] = _line_notes(profile)
    if projection:
        line["projection"] = projection
    return line


def fragrance_refusal(reason: str) -> dict[str, Any]:
    """A fragrance request refused before or by the provider; never its input."""
    return {"status": reason, "say": _FRAGRANCE_SAY[reason], "fragrances": []}


def found_fragrances(
    answer: FragranceAnswer, *, for_someone_else: bool = False
) -> dict[str, Any]:
    """What `find_fragrances` tells the model about an advisor's answer."""
    lines = []
    for item in answer.items:
        if answer.status == "other_version":
            fit = "other_version"
        elif answer.nothing_matched or not item.reasons:
            fit = "also_in_index"
        else:
            fit = "match"
        line = fragrance_line(item.profile, item.projection_label)
        lines.append({**line, "reasons": list(item.reasons), "fit": fit})
    payload: dict[str, Any] = {
        "status": answer.status,
        "taste_used": list(answer.taste_used),
        "generic": answer.generic,
        "relaxed": answer.relaxed,
        "nothing_matched": answer.nothing_matched,
        "fragrances": lines,
    }
    if answer.status == "needs_question" and answer.question is not None:
        words = FRAGRANCE_QUESTIONS[answer.question]
        about = " about the person it is for" if for_someone_else else ""
        payload["question"] = answer.question
        payload["ask"] = words
        payload["say"] = (
            f'Ask exactly this one question{about}, and nothing else: "{words}"'
        )
        return payload
    if answer.status != "results":
        payload["say"] = _FRAGRANCE_SAY[answer.status]
        return payload
    said = [_PRESENT]
    if not lines:
        said.append("Nothing in 10ML fits: say so and offer to change the search.")
    if any(line["fit"] == "also_in_index" for line in lines):
        said.append(
            "A fragrance with fit also_in_index does not match their taste: present "
            "it as also in the index, never as a match."
        )
    if answer.generic:
        said.append("These are popular picks, not personalised: say so.")
    if answer.relaxed:
        said.append("10ML loosened the filters to find these: say so.")
    payload["say"] = " ".join(said)
    return payload


def _compared(comparison: FragranceComparison) -> dict[str, Any]:
    """The comparison's note tags; never the provider's written differences."""
    return {
        "compared": [_clip(p.id) for p in comparison.perfumes],
        "shared_notes": [_clip(n) for n in comparison.shared_notes][:_COMPARED_NOTES],
        "unique_notes": {
            _clip(key): [_clip(n) for n in notes][:_LINE_NOTES]
            for key, notes in comparison.unique_notes.items()
        },
        "shared_accords": [_clip(a) for a in comparison.shared_accords][:_LINE_NOTES],
    }


def inspected_fragrances(inspection: FragranceInspection) -> dict[str, Any]:
    """What `inspect_fragrances` tells the model about a lookup."""
    if inspection.status == "unavailable":
        return fragrance_refusal("unavailable")
    items: list[dict[str, Any]] = []
    for item in inspection.items:
        entry: dict[str, Any] = {"status": item.status}
        if item.profile is not None:
            entry.update(fragrance_line(item.profile, item.projection_label))
            entry["conflicts"] = list(item.conflicts)
            entry["in_comparison"] = item.in_comparison
        items.append(entry)
    said = [
        _PRESENT
        + " Mention a conflict with their saved taste only as listed in conflicts."
    ]
    said.extend(
        _INSPECTED_SAY[status]
        for status in dict.fromkeys(item.status for item in inspection.items)
        if status in _INSPECTED_SAY
    )
    payload: dict[str, Any] = {
        "status": "results",
        "say": " ".join(said),
        "fragrances": items,
    }
    if inspection.comparison is not None:
        payload["comparison"] = _compared(inspection.comparison)
    return payload


def _tool_content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str)


class LangGraphShopperAgent:
    """`ShopperAgent` over a LangGraph with a checkpointer."""

    def __init__(
        self,
        chat: Callable[[], BaseChatModel],
        profiles: ProfileStore,
        hunts: HuntStore,
        clock: Clock,
        checkpointer: BaseCheckpointSaver[Any],
        find_products: FindProducts | None = None,
        study_begin: Callable[[str, str], Any] | None = None,
        prompt: str | None = None,
        window_tokens: int = 64_000,
        max_tool_calls: int = 4,
        pending_retention: timedelta = PENDING_RETENTION,
        threads: Callable[[], Awaitable[Sequence[str]]] | None = None,
        fragrance: FragranceAdvisor | None = None,
    ) -> None:
        self._chat = chat
        self._profiles = profiles
        self._hunts = hunts
        self._clock = clock
        self._tools = ShopperTools(
            profiles, hunts, find_products, study_begin, fragrance
        )
        base = prompt if prompt is not None else PROMPT_FILE.read_text("utf-8")
        # the fragrance rules only with the fragrance tools
        self._prompt = base if fragrance is None else f"{base}\n\n{FRAGRANCE_PROMPT}"
        self.prompt_version = prompt_version(self._prompt)
        self._window = window_tokens
        self._cap = max_tool_calls
        self._pending_retention = pending_retention
        self._checkpointer = checkpointer
        self._threads = threads
        self._graph = self._compile(checkpointer)

    # --- the graph

    def _compile(
        self, checkpointer: BaseCheckpointSaver[Any]
    ) -> CompiledStateGraph[AgentState, TurnContext, AgentState, AgentState]:
        graph = StateGraph(AgentState, context_schema=TurnContext)
        graph.add_node("prepare", self._prepare)
        graph.add_node("model", self._model)
        graph.add_node("tools", self._run_tools)
        graph.add_node("finish", self._finish)
        graph.add_edge(START, "prepare")
        graph.add_edge("prepare", "model")
        graph.add_conditional_edges("model", self._after_model, ["tools", "finish"])
        graph.add_edge("tools", "model")
        graph.add_edge("finish", END)
        return graph.compile(checkpointer=checkpointer)

    async def _prepare(self, state: AgentState, runtime: Ctx) -> AgentState:
        ctx = runtime.context
        profile = await self._profiles.load(ctx.user_key)
        open_hunts = await self._hunts.open_hunts(ctx.user_key)
        turns = tuple(
            Turn(t["role"], t["text"])  # type: ignore[arg-type]
            for t in state.get("turns", [])
        )
        folded = await compact(
            state.get("summary"),
            turns,
            window_tokens=self._window,
            summarise=self._summarise,
        )
        kept = _fresh(state.get("pending") or {}, ctx.now - self._pending_retention)
        entry = kept.get(ctx.conversation_id)
        if entry is not None:
            try:
                ctx.pending = PendingGarmentSearch.model_validate(entry["search"])
            except ValidationError, KeyError, TypeError:
                # stored by another version of the app: dropped, never a failed turn
                _log.warning("pending_search_unreadable")
                kept = {k: v for k, v in kept.items() if k != ctx.conversation_id}
            else:
                ctx.asked = ctx.pending.question
        if self._tools.has_fragrance:
            asked, scope = _fragrance_task(
                state.get("fragrance_pending"),
                ctx.conversation_id,
                ctx.now - self._pending_retention,
            )
            ctx.fragrance_asked_before = ctx.fragrance_asked = asked
            ctx.fragrance_scope = scope
        return {
            "turns": [{"role": t.role, "text": t.text} for t in folded.turns],
            "summary": folded.summary,
            "pending": kept,
            "system": self._system(profile, ctx.now),
            "context_note": self._note(open_hunts, state.get("text", ""), ctx.pending),
            "scratch": [],
            "calls": 0,
            "rounds": 0,
        }

    def _system(self, profile: Profile, now: datetime) -> str:
        # The style quiz reaches the model only as the compact style context
        # (liked and avoided choices, season, headline archetypes), and, with the
        # fragrance tools on, the fragrance taste only as the compact fragrance
        # context (liked and avoided notes, occasions, fragrance-free, from the
        # quiz or else the stated scents); never the quiz answers, scores, moods
        # or favourites. The privacy notice lists both.
        # a budget that waited too long for its currency is not shown as waiting
        facts = profile.without_expired_pending(now).model_dump(
            mode="json",
            exclude={"personal_style", "fragrance", "scents"},
        )
        style = style_context(profile)
        if style:
            facts["style"] = style
        if self._tools.has_fragrance:
            fragrance = fragrance_context(profile)
            if fragrance:
                facts["fragrance"] = fragrance
        return f"{self._prompt}\n\n{memory_section(facts)}"

    def _note(
        self,
        hunts: Sequence[Any],
        text: str,
        pending: PendingGarmentSearch | None = None,
    ) -> str:
        lines = (
            "\n".join(
                f"- #{h.id} {h.text}"
                + (f" (accepted: {', '.join(h.acks)})" if h.acks else "")
                for h in hunts
            )
            or "none"
        )
        context = {"hunts": lines}
        if self._tools.can_search:
            context["search"] = (
                "The search tool works right now. Call it afresh when they ask for a "
                "search, whatever an earlier reply of yours said."
            )
        if pending is not None:
            context["garment_search"] = pending_note(pending)
        if not text:
            context["opening"] = OPENING
        return render_context(context)

    async def _summarise(self, summary: str | None, older: Sequence[Turn]) -> str:
        said = "\n".join(f"{t.role}: {t.text}" for t in older)
        before = f"Earlier summary:\n{summary}\n\n" if summary else ""
        answer = await invoke_retrying(
            self._chat(),
            [SystemMessage(SUMMARY_ASK), HumanMessage(f"{before}{said}")],
        )
        return content_text(answer.content).strip()

    def _messages(
        self, state: AgentState, now: datetime, profile: Profile | None = None
    ) -> list[BaseMessage]:
        # a fact saved this turn shows at once; the next turn reads it afresh
        system = state["system"] if profile is None else self._system(profile, now)
        messages: list[BaseMessage] = [SystemMessage(system)]
        if state.get("summary"):
            messages.append(HumanMessage(render_summary(state["summary"] or "")))
        for turn in state.get("turns", []):
            messages.append(
                HumanMessage(turn["text"])
                if turn["role"] == "user"
                else AIMessage(turn["text"])
            )
        messages.append(HumanMessage(state["context_note"]))
        if state.get("text"):
            messages.append(HumanMessage(state["text"]))
        messages.extend(state.get("scratch", []))
        return messages

    async def _model(self, state: AgentState, runtime: Ctx) -> AgentState:
        ctx = runtime.context
        calls, rounds = state.get("calls", 0), state.get("rounds", 0)
        chat = self._chat()
        # past the cap, or after too many rounds of unknown tools, the model must answer
        if calls < self._cap and rounds < self._cap + 3:
            chat = chat.bind_tools(self._tools.build(ctx))  # type: ignore[assignment]
        try:
            answer = await invoke_retrying(
                chat, self._messages(state, ctx.now, ctx.profile)
            )
        except Exception as error:  # noqa: BLE001 - every failure is the same ChatFailed
            _log.warning("agent_model_failed", error_type=type(error).__name__)
            raise ChatFailed("") from None
        return {
            "scratch": [*state.get("scratch", []), answer],
            "rounds": rounds + 1,
        }

    def _after_model(self, state: AgentState) -> str:
        last = state["scratch"][-1]
        wants = isinstance(last, AIMessage) and bool(last.tool_calls)
        return (
            "tools" if wants and state.get("rounds", 0) <= self._cap + 3 else "finish"
        )

    async def _run_tools(self, state: AgentState, runtime: Ctx) -> AgentState:
        last = state["scratch"][-1]
        assert isinstance(last, AIMessage)
        tools = {tool.name: tool for tool in self._tools.build(runtime.context)}
        used = state.get("calls", 0)
        results: list[BaseMessage] = []
        if any(
            request["name"] in ("search_garment", "find_fragrances", "save_scents")
            and request["name"] in tools
            and (request.get("args") or {}).get("for_someone_else") is True
            for request in last.tool_calls
        ):
            # a save asked for before the gift search in the same answer
            runtime.context.for_someone_else = True
        for request in last.tool_calls:
            tool = tools.get(request["name"])
            args = dict(request.get("args") or {})
            if tool is None:
                # not a real attempt at a tool, so it does not use up the cap
                payload: dict[str, Any] = {"error": "unknown_tool"}
            elif used >= self._cap:
                payload = {"error": "too_many_tool_calls", "refused": True}
            else:
                used += 1
                payload = await self._call(tool, args)
            results.append(
                ToolMessage(_tool_content(payload), tool_call_id=request["id"])
            )
        return {"scratch": [*state["scratch"], *results], "calls": used}

    @staticmethod
    async def _call(tool: BaseTool, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return await tool.ainvoke(args)  # type: ignore[no-any-return]
        except HuntRejected as rejected:
            # a hunt that gives orders or is too long; the reason never echoes it
            return {"error": "hunt_rejected", "reason": str(rejected)}
        except HuntNotFound:
            return {"error": "no_such_hunt"}
        except ValidationError as invalid:
            return bad_input(invalid)
        except ValueError, ArithmeticError:
            return bad_input()
        except UpstreamError:
            return {"error": "store_unavailable"}
        except Exception:  # noqa: BLE001 - a failing tool is a tool result, not a crash
            _log.warning("agent_tool_failed")
            return {"error": "tool_error"}

    async def _finish(self, state: AgentState, runtime: Ctx) -> AgentState:
        ctx = runtime.context
        last = state["scratch"][-1]
        reply = content_text(last.content).strip() or NO_REPLY
        turns = list(state.get("turns", []))
        if state.get("text"):
            turns.append({"role": "user", "text": state["text"]})
        turns.append({"role": "assistant", "text": reply})
        done: AgentState = {
            "turns": turns,
            "reply": reply,
            "scratch": [],
            "pending": self._kept_pending(state.get("pending") or {}, ctx),
        }
        if ctx.fragrance_changed:
            # only a fragrance call writes it; stale entries go with the write
            asked = _fresh(
                state.get("fragrance_pending") or {},
                ctx.now - self._pending_retention,
            )
            asked.pop(ctx.conversation_id, None)
            # a gift's entry stays after its results, so its scope lasts
            if ctx.fragrance_asked or ctx.fragrance_scope == "other":
                asked[ctx.conversation_id] = {
                    "at": ctx.now.isoformat(),
                    "asked": list(ctx.fragrance_asked),
                    "scope": ctx.fragrance_scope,
                }
            done["fragrance_pending"] = asked
        return done

    @staticmethod
    def _kept_pending(
        pending: dict[str, dict[str, Any]], ctx: TurnContext
    ) -> dict[str, dict[str, Any]]:
        """The pending searches after this turn: an optional question passed over
        is suppressed for the rest of the task."""
        search = ctx.pending
        if search is None:
            return pending
        passed = _passed_over(ctx)
        if passed is not None:
            search = search.model_copy(
                update={
                    "suppressed": search.suppressed | {passed.field},
                    "question": None if search.question == passed else search.question,
                }
            )
            ctx.pending_changed = True
        if not ctx.pending_changed:
            return pending
        entry = {"at": ctx.now.isoformat(), "search": search.model_dump(mode="json")}
        return {**pending, ctx.conversation_id: entry}

    # --- the port

    async def turn(
        self,
        user_key: str,
        text: str,
        now: datetime,
        last_search: Any | None = None,
        conversation_id: str = "",
    ) -> ShopperReply:
        ctx = TurnContext(
            user_key=user_key,
            now=now,
            last_search=last_search,
            conversation_id=conversation_id,
            text=text,
        )
        out = await self._graph.ainvoke(
            {"text": text},
            config={
                "configurable": {"thread_id": user_key},
                # on every LangChain span of the turn, content hidden or not
                "metadata": {
                    "prompt_name": PROMPT_NAME,
                    "prompt_version": self.prompt_version,
                },
            },
            context=ctx,
        )
        return ShopperReply(
            text=out["reply"],
            searches=tuple(ctx.searches),
            profile=ctx.profile,
            study=ctx.study,
            fragrances=tuple(ctx.fragrance_parts),
        )

    # --- retention

    async def expire_pending(self, older_than: datetime) -> int:
        """Drop every pending garment search, and every conversation's fragrance
        questions, last touched before `older_than`, in every person's thread, then
        keep only each thread's latest checkpoint, so no earlier checkpoint still
        holds what was dropped (here, at a turn, or replaced by a new one). A thread
        written before the fragrance key existed is read as it is. Returns how many
        were dropped here; one thread's failure is left for the next run."""
        dropped = 0
        for thread_id in await self._thread_ids():
            config: Any = {"configurable": {"thread_id": thread_id}}
            try:
                snapshot = await self._graph.aget_state(config)
                pending = snapshot.values.get("pending") or {}
                kept = _fresh(pending, older_than)
                asked = snapshot.values.get("fragrance_pending") or {}
                asked_kept = _fresh(asked, older_than)
                # Not atomic: a turn of this person that writes its checkpoint
                # between the read above and this write has its pending change
                # (a new or updated search for its conversation) overwritten by
                # the older map. Re-reading here would only narrow the window;
                # the graph's update has no compare-and-set. Acceptable: it needs
                # an expired entry in the same thread, a daily purge racing a
                # turn, and costs only that chat context (the next search starts
                # afresh); the results already shown stay in the conversation.
                update: AgentState = {}
                if len(kept) != len(pending):
                    update["pending"] = kept
                if len(asked_kept) != len(asked):
                    update["fragrance_pending"] = asked_kept
                if update:
                    await self._graph.aupdate_state(config, update, as_node="finish")
                await self._keep_latest(thread_id, config)
            except Exception:  # noqa: BLE001 - left for the next run
                _log.warning("pending_expiry_failed")
                continue
            dropped += len(pending) - len(kept) + len(asked) - len(asked_kept)
        return dropped

    async def _keep_latest(self, thread_id: str, config: Any) -> None:
        """Only the thread's latest checkpoint stays. A saver without pruning (the
        in-memory one) has the thread rewritten from its latest state instead."""
        try:
            await self._checkpointer.aprune([thread_id])
        except NotImplementedError:
            history = [c async for c in self._checkpointer.alist(config, limit=2)]
            if len(history) < 2:
                return
            values = (await self._graph.aget_state(config)).values
            await self._checkpointer.adelete_thread(thread_id)
            await self._graph.aupdate_state(config, values, as_node="finish")

    async def _thread_ids(self) -> Sequence[str]:
        if self._threads is not None:
            return await self._threads()
        seen: dict[str, None] = {}
        async for saved in self._checkpointer.alist(None):
            seen[saved.config["configurable"]["thread_id"]] = None
        return tuple(seen)


def _touched(entry: Any) -> datetime | None:
    """When a pending entry (a garment search or fragrance questions) was last
    touched; None when it carries no readable time."""
    try:
        return datetime.fromisoformat(entry["at"])
    except KeyError, TypeError, ValueError:
        return None


def _fresh(
    pending: dict[str, dict[str, Any]], older_than: datetime
) -> dict[str, dict[str, Any]]:
    """The pending entries touched at or after `older_than`; one without a
    readable time is dropped."""
    return {
        conversation: entry
        for conversation, entry in pending.items()
        if (at := _touched(entry)) is not None and at >= older_than
    }


_QUESTIONS: tuple[Question, ...] = ("scents", "occasion")


def _fragrance_task(
    stored: dict[str, dict[str, Any]] | None, conversation: str, older_than: datetime
) -> tuple[tuple[Question, ...], Literal["self", "other"]]:
    """The fragrance questions this conversation's task has asked, and whom it
    is for, from the checkpoint: none and self when there is no entry, it is
    stale or it is unreadable; an entry from before the scope reads as self."""
    entry = _fresh(stored or {}, older_than).get(conversation)
    if entry is None:
        return (), "self"
    said = entry.get("asked")
    asked = tuple(q for q in _QUESTIONS if isinstance(said, list) and q in said)
    return asked, "other" if entry.get("scope") == "other" else "self"
