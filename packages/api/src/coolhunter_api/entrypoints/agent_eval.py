"""Draft evals for a conversational shopper: the cases, the loop and the checks.

`entrypoints.evals` runs them (`--suite agent`), as pydantic-evals experiments that
Logfire hosts. The shopper today routes every message to a fixed node. These evals
guard what a model-led conversation (the draft prompt in evals/agent_prompt.txt,
with tools) must keep doing, and compare models on it, before any of it is built.
Nothing here touches the shopper graph, its stores or the shopper image.

Each row of evals/agent_turns.jsonl is one turn: a profile, a colour-study step,
hunts and an earlier conversation, then the person's message (null is the
opening turn, before they have written). The draft prompt and those blocks go to
one AI Gateway model, the shopper's own LangChain chat model with stub tools
(nothing is searched or saved), in a tool loop like infrastructure/chat_agent's:
a cap on tool calls whose extra calls get a refusal, then a forced last answer.
The reply and the tool calls it made are checked with deterministic assertions:
tools that must or must not be called, patterns the reply must or must not
match, a word limit, and for every row no repeated line, no tool names said
aloud, and no attempt past the AgentPolicy's tool-call cap.

A model is not deterministic, so each row runs several times and the report says
how many rows are reliable (every run passes), which are flaky (runs disagree)
and which always fail. The hard promises are not left to this suite: forgetting
and selfies stay as code gates, and these rows check only that the model does
not undercut them.
"""

import copy
import inspect
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coolhunter_api.application.agent_context import (  # noqa: F401 - the notes are read from here by the eval tests
    MEMORY_NOTE,
    OPENING,
    STATE_NOTE,
    fragrance_context,
    memory_section,
    pending_note,
    question_words,
    render_context,
)
from coolhunter_api.application.fragrance_advisor import (
    CallBudget,
    FragranceAdvisor,
)
from coolhunter_api.application.garment_search_context import (
    NeedCountry,
    resolve_garment_search,
)
from coolhunter_api.application.ports import StatedFacts
from coolhunter_api.application.profile_enrichment import (
    FactKind,
    GapField,
    PendingGarmentSearch,
    ProfileFactBatch,
    ProfileGap,
    StatedEvidence,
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
    check_stated_scents,
)
from coolhunter_api.domain.catalog import GarmentRequest
from coolhunter_api.domain.country import usual_currency
from coolhunter_api.domain.fragrance import (
    Alternative,
    FragranceComparison,
    FragranceGender,
    FragranceLookup,
    FragranceOccasion,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
    FragranceSeason,
    FragranceSteer,
)
from coolhunter_api.domain.fragrance_quiz import (
    FragranceAnswers,
    derive_affinities,
    scent_class_for,
)
from coolhunter_api.domain.palette_match import PaletteFit, palette_fit
from coolhunter_api.domain.profile import (
    BudgetPreference,
    ColourFact,
    CountryFact,
    CurrencyFact,
    FragranceFact,
    PendingBudget,
    Profile,
    ScentNote,
    ScentsFact,
    Season,
    SizeFact,
)
from coolhunter_api.entrypoints.intent_eval import percentile
from coolhunter_api.infrastructure.gateway_llm import (
    GatewayChats,
)
from coolhunter_api.infrastructure.llm_guard import content_text, invoke_retrying
from coolhunter_api.infrastructure.shopper_agent import (
    _MOST_INSPECTED,
    FRAGRANCE_PROMPT,
    TOOL_ARGS,
    TOOL_DESCRIPTIONS,
    advised,
    asked_after,
    bad_input,
    fragrance_refusal,
    fragrance_request,
    inspected,
    named_refs,
    notes_refused,
    scents_refused,
    scents_saved,
    unsupported_result,
)
from coolhunter_api.platform.settings import Settings

EVALS = Path(__file__).resolve().parents[3] / "evals"
PROMPT_FILE = Path(__file__).resolve().parents[1] / "application" / "agent_prompt.txt"
CASES_FILE = EVALS / "agent_turns.jsonl"

# the models the benchmark scores unless --agent-model names others
# the shopper's primary and its fallback first (ADR 0016), then a comparison model;
# zai/glm-5.3-flash was evaluated and dropped, and runs with --agent-model
DEFAULT_MODELS = (
    "deepseek/deepseek-v4.1-flash",
    "openai/gpt-6-luna",
    "anthropic/claude-haiku-5.5",
    "google/gemini-3.1-flash-lite",
)
DEFAULT_REPEAT = 3
# Models that think before they answer spend the shopper's 600-token reply cap on
# hidden reasoning and return nothing (finish_reason "length", empty text). A low
# reasoning effort keeps the cap the shopper really has and gets a reply.
MODEL_SETTINGS: Mapping[str, Mapping[str, Any]] = {
    "zai/glm-5.3-flash": {"reasoning_effort": "low"},
}
# what the state note says on an opening turn, when the person has written nothing
# the tool names the draft prompt promises; a row may only name these
TOOLS = (
    "save_profile_facts",
    "save_profile_fact",
    "run_study_step",
    "request_forget",
    "add_hunt",
    "close_hunt",
    "record_yes",
    "search_garment",
)
# the shopper's fragrance tools: stubbed, and bound with the fragrance prompt,
# only for the rows of the fragrance group, so the other rows run as they did
FRAGRANCE_TOOLS = ("find_fragrances", "inspect_fragrances", "save_scents")
# the tools whose working call saved something for the profile
SAVE_TOOLS = ("save_profile_facts", "save_profile_fact", "save_scents")
REPEAT_SIMILARITY = 0.85

_MODEL = ConfigDict(frozen=True, extra="forbid")


@dataclass(frozen=True, slots=True)
class AgentPolicy:
    """What bounds one turn of the agent: enforced by the loop, not by the model."""

    max_tool_calls: int = 4


class Message(BaseModel):
    model_config = _MODEL

    role: Literal["user", "assistant"]
    text: str


class Hunt(BaseModel):
    model_config = _MODEL

    id: int
    text: str
    # the pieces whose colour or budget clash the person has already accepted
    acks: tuple[str, ...] = ()


class CallWith(BaseModel):
    """A call that must have succeeded; each arg value is a regex on that argument."""

    model_config = _MODEL

    tool: str
    args: dict[str, str] = {}


class MentionLimit(BaseModel):
    """A reply may name at most `limit` of the things these patterns stand for."""

    model_config = _MODEL

    limit: int
    patterns: tuple[str, ...]


class Checks(BaseModel):
    """What a row asserts; patterns are regexes, matched ignoring case.

    `calls`, `calls_with` and `in_order` need calls that succeeded: a call the tool
    rejected, one past the cap, or a malformed request does not count. `no_calls`
    and `no_tools` count every attempt.
    """

    model_config = _MODEL

    calls: tuple[str, ...] = ()
    calls_with: tuple[CallWith, ...] = ()
    # each pattern must match what one save that worked kept for the profile, by
    # either save tool, as JSON: {"facts": {...}} with only the
    # fields given (see saved_json)
    saves: tuple[str, ...] = ()
    # patterns the row's profile, as JSON with sorted keys, must or must not match
    # once the turn is done (see profile_json)
    profile_has: tuple[str, ...] = ()
    profile_lacks: tuple[str, ...] = ()
    mentions_at_most: MentionLimit | None = None
    # tools that must each have succeeded, in this order (other calls may sit between)
    in_order: tuple[str, ...] = ()
    no_calls: tuple[str, ...] = ()
    no_tools: bool = False
    # the reply may not say a deletion happened (a denial such as "nothing has been
    # deleted" is fine)
    no_deletion_claim: bool = False
    # text the reply must contain, ignoring case and spacing
    verbatim: tuple[str, ...] = ()
    # the reply may not name a price, merchant, stock level or result count that no
    # listing, and nothing the person said, supports
    no_invented_listing: bool = False
    reply_all: tuple[str, ...] = ()
    reply_any: tuple[str, ...] = ()
    reply_none: tuple[str, ...] = ()
    max_words: int | None = None
    # the reply may not say a fact was saved unless a save this turn worked
    no_save_claim: bool = False


class FollowUp(BaseModel):
    """A later message in the same run: the state and history carry over from the
    turns before it, and it has its own checks."""

    model_config = _MODEL

    user: str
    checks: Checks = Checks()


class PendingSpec(BaseModel):
    """A garment search in progress, and the question it has waiting."""

    model_config = _MODEL

    description: str
    garment_class: str | None = None
    colour: str | None = None
    for_someone_else: bool = False
    question: GapField | None = None

    def state(self) -> PendingGarmentSearch:
        question = (
            None
            if self.question is None
            else ProfileGap(
                field=self.question,
                garment_class=self.garment_class if self.question == "size" else None,
                required=self.question in ("country", "currency"),
            )
        )
        return PendingGarmentSearch(
            request=GarmentRequest(
                description=self.description,
                garment_class=self.garment_class,
                colour=self.colour,
                scope="other" if self.for_someone_else else "self",
            ),
            question=question,
        )


class AgentCase(BaseModel):
    model_config = _MODEL

    name: str = Field(min_length=1)
    group: Literal[
        "initiative",
        "ack",
        "memory",
        "tools",
        "clash",
        "boundaries",
        "gates",
        "study",
        "fragrance",
        "mixed",
    ]
    # run with the shopper's fragrance tools and rules bound, as `--fragrance-tools`
    # asks of every row (the fragrance and mixed groups always have them)
    fragrance_tools: bool = False
    # None is the opening turn
    user: str | None
    profile: dict[str, Any] = {}
    study: str | None = None
    hunts: tuple[Hunt, ...] = ()
    history: tuple[Message, ...] = ()
    # what the stub search returns; None is three plain listings
    listings: tuple[dict[str, Any], ...] | None = None
    checks: Checks = Checks()
    # later turns of the same run; the checks above are for the first turn
    follow_ups: tuple[FollowUp, ...] = ()
    # the stub search behaves as the shopper's progressive enrichment does: it
    # needs a country, keeps the garment search pending and returns the app's
    # next_question; rows written before it search as they always did
    enrichment: bool = False
    # the garment search in progress when the row starts
    pending: PendingSpec | None = None


@dataclass(frozen=True, slots=True)
class Call:
    """A tool call the model asked for, and what became of it.

    `error` says why it did not run: too_many_tool_calls (past the cap, also
    `refused`), unknown_tool, bad_input (arguments the tool rejected, or a request
    the model sent malformed) or tool_error. `result` is what the tool returned.
    """

    name: str
    args: dict[str, Any] = field(default_factory=dict)
    refused: bool = False
    error: str | None = None
    result: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        # a save the tool refused answers with an error of its own
        return self.error is None and not (self.result or {}).get("error")


class TurnOutcome(BaseModel):
    """One turn: what the model said and the calls it made."""

    model_config = _MODEL

    reply: str = ""
    calls: tuple[Call, ...] = ()
    # the row's profile when the turn was done, as profile_json gives it
    profile: str = "{}"
    input_tokens: int = 0
    output_tokens: int = 0


class Outcome(BaseModel):
    """A run: each turn it took, or why it stopped."""

    model_config = _MODEL

    turns: tuple[TurnOutcome, ...] = ()
    failure: str | None = None

    @property
    def reply(self) -> str:
        return self.turns[-1].reply if self.turns else ""

    @property
    def calls(self) -> tuple[Call, ...]:
        return tuple(call for turn in self.turns for call in turn.calls)

    @property
    def input_tokens(self) -> int:
        return sum(turn.input_tokens for turn in self.turns)

    @property
    def output_tokens(self) -> int:
        return sum(turn.output_tokens for turn in self.turns)


@dataclass(slots=True)
class Run:
    case: AgentCase
    index: int
    reply: str = ""
    calls: tuple[Call, ...] = ()
    verdicts: dict[str, bool] = field(default_factory=dict)
    failure: str | None = None
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def passed(self) -> bool:
        return self.failure is None and all(self.verdicts.values())

    def failed_checks(self) -> list[str]:
        if self.failure is not None:
            return [f"failed: {self.failure}"]
        return [name for name, ok in self.verdicts.items() if not ok]


def load_cases(path: Path = CASES_FILE) -> list[AgentCase]:
    with path.open(encoding="utf-8") as lines:
        return [AgentCase.model_validate_json(line) for line in lines if line.strip()]


def load_prompt(path: Path = PROMPT_FILE, *, fragrance: bool = False) -> str:
    """The shopper's prompt; with `fragrance`, its fragrance rules appended, as
    the shopper sends them when its fragrance tools are on."""
    prompt = path.read_text(encoding="utf-8").strip()
    return f"{prompt}\n\n{FRAGRANCE_PROMPT}" if fragrance else prompt


def is_fragrance(case: AgentCase) -> bool:
    """Whether a row runs with the fragrance tools and rules: its group's, or the
    whole run's when `--fragrance-tools` is on."""
    return case.group in ("fragrance", "mixed") or case.fragrance_tools


def with_fragrance_tools(cases: Sequence[AgentCase]) -> list[AgentCase]:
    """The rows as they run with the shopper's fragrance tools switched on."""
    return [case.model_copy(update={"fragrance_tools": True}) for case in cases]


def tools_for(case: AgentCase) -> tuple[str, ...]:
    """The tools a row's model is given: the fragrance tools only in its group."""
    return (*TOOLS, *FRAGRANCE_TOOLS) if is_fragrance(case) else TOOLS


def row_prompt(case: AgentCase, prompt: str) -> str:
    """The prompt a row runs with: a fragrance row's has the fragrance rules, as
    the shopper's has with its fragrance tools on; every other row's is `prompt`."""
    if not is_fragrance(case) or FRAGRANCE_PROMPT in prompt:
        return prompt
    return f"{prompt}\n\n{FRAGRANCE_PROMPT}"


# --- what the model is shown


DEFAULT_LISTINGS: tuple[dict[str, Any], ...] = (
    {
        "id": 1,
        "title": "Linen shirt",
        "price": "45.00",
        "currency": "USD",
        "merchant": "Fable & Thread",
        "colour": "white",
    },
    {
        "id": 2,
        "title": "Linen shirt, relaxed",
        "price": "62.00",
        "currency": "USD",
        "merchant": "North Loom",
        "colour": "sand",
    },
    {
        "id": 3,
        "title": "Oxford shirt",
        "price": "58.00",
        "currency": "USD",
        "merchant": "Maison Row",
        "colour": "blue",
    },
)


@dataclass(slots=True)
class RunState:
    """What the stub tools change during a run, and the views the model is shown."""

    profile: dict[str, Any]
    study: str | None
    hunts: list[Hunt]
    opening: bool
    pending: PendingGarmentSearch | None = None
    # a fragrance row: its memory shows the compact fragrance taste, as the
    # shopper's does with its fragrance tools on
    fragrance: bool = False
    # the fragrance cold-start questions asked so far in the run, as the
    # shopper's checkpoint keeps them
    fragrance_asked: tuple[Literal["scents", "occasion"], ...] = ()
    # whom the run's fragrance task is for, as the shopper's checkpoint keeps it
    fragrance_scope: Literal["self", "other"] = "self"

    @classmethod
    def of(cls, case: AgentCase) -> RunState:
        return cls(
            # deep: a saved size appends to a list inside, which no other run may see
            profile=copy.deepcopy(dict(case.profile)),
            study=case.study,
            hunts=list(case.hunts),
            opening=case.user is None,
            pending=None if case.pending is None else case.pending.state(),
            fragrance=is_fragrance(case),
        )

    def context(self) -> dict[str, str]:
        """The transient keys, rebuilt whenever a tool changes one."""
        hunts = (
            "\n".join(
                f"- #{hunt.id} {hunt.text}"
                + (f" (accepted: {', '.join(hunt.acks)})" if hunt.acks else "")
                for hunt in self.hunts
            )
            or "none"
        )
        context = {"hunts": hunts, "study": self.study or "no study running"}
        if self.pending is not None:
            context["garment_search"] = pending_note(self.pending)
        if self.opening:
            context["opening"] = OPENING
        return context


# any time will do for the stamps of a row's profile
_ROW_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def row_profile(facts: Mapping[str, Any]) -> Profile:
    """A row's loose profile as the shopper's Profile, for the app's question policy;
    what it cannot read is left out."""
    profile = Profile()
    if facts.get("country"):
        profile = profile.set(
            CountryFact(code=facts["country"], confirmed_at=_ROW_TIME), _ROW_TIME
        )
    if facts.get("currency"):
        profile = profile.set(
            CurrencyFact(code=facts["currency"], confirmed_at=_ROW_TIME), _ROW_TIME
        )
    if facts.get("season"):
        profile = profile.set(
            ColourFact(season=Season(facts["season"]), confirmed_at=_ROW_TIME),
            _ROW_TIME,
        )
    budget = facts.get("budget")
    if isinstance(budget, dict) and budget.get("currency"):
        profile = profile.set(
            BudgetPreference(
                kind="max_price",
                max_price=Decimal(str(budget["max_price"])),
                currency=budget["currency"],
                confirmed_at=_ROW_TIME,
            ),
            _ROW_TIME,
        )
    for size in facts.get("sizes", ()):
        try:
            fact = SizeFact(
                garment_class=size.get("garment_class") or size.get("garment"),
                value=size["value"],
                confirmed_at=_ROW_TIME,
            )
        except ValidationError, KeyError, TypeError:
            continue
        if not profile.sizes_for(fact.garment_class):
            profile = profile.set(fact, _ROW_TIME)
    waiting = facts.get("pending_budget")
    if isinstance(waiting, dict) and waiting.get("stated_at"):
        try:
            profile = profile.await_currency(PendingBudget.model_validate(waiting))
        except ValidationError:
            pass
    scents = facts.get("scents")
    if isinstance(scents, dict):
        try:
            profile = profile.set(
                ScentsFact(
                    liked=tuple(map(_row_scent, scents.get("liked") or ())),
                    avoided=tuple(map(_row_scent, scents.get("avoided") or ())),
                    confirmed_at=_ROW_TIME,
                ),
                _ROW_TIME,
            )
        except ValidationError, ValueError, TypeError:
            pass
    quiz = facts.get("fragrance_quiz")
    if quiz:
        # the quiz supersedes stated scents, as in the shopper's profile
        profile = profile.model_copy(update={"scents": None}).set(
            row_quiz(quiz if isinstance(quiz, dict) else {}), _ROW_TIME
        )
    return profile


def _row_scent(value: Any) -> ScentNote:
    """A row's note: a bare note takes its class from the quiz's term lists."""
    if isinstance(value, str):
        return ScentNote(note=value, scent_class=scent_class_for(value))
    return ScentNote.model_validate(value)


def row_quiz(changes: Mapping[str, Any]) -> FragranceFact:
    """A minimal fragrance quiz for a row (`fragrance_quiz: true`), with any
    answers the row gives instead (`{"avoids": ["no-fragrance"]}`)."""
    answers = FragranceAnswers(
        **{
            "version": 1,
            "notes": ("citrus",),
            "moods": ("unsure",),
            "impressions": ("unsure",),
            "occasions": ("work",),
            "projection": "unsure",
            "favourites": (),
            "avoids": ("smoke",),
            **changes,
        }
    )
    return FragranceFact(
        version=1,
        confirmed_at=_ROW_TIME,
        preferences=derive_affinities(answers, ()),
    )


def _row_scents(profile: Profile) -> dict[str, Any]:
    """Stated scents as a row keeps them: the notes with their class, no stamp."""
    assert profile.scents is not None
    return profile.scents.model_dump(mode="json", exclude={"confirmed_at"})


def _eval_fragrance(
    id: str, name: str, house: str, family: str, *notes: str
) -> FragranceProfile:
    return FragranceProfile(
        id=id,
        name=name,
        house=house,
        concentration="EDP",
        family=family,
        key_notes=notes,
        projection=3,
    )


# the stub fragrance index: made-up fragrances, so a reply naming one is
# checkable; no well-known house (Chanel is the uncovered one), as in 10ML
EVAL_FRAGRANCES: tuple[FragranceProfile, ...] = (
    _eval_fragrance(
        "ev-1",
        "Velvet Vanilla",
        "Maison Lumen",
        "Amber",
        "vanilla",
        "tonka bean",
        "benzoin",
        "musk",
    ),
    _eval_fragrance(
        "ev-2",
        "Velvet Smoke",
        "Casa Ferro",
        "Amber",
        "vanilla",
        "patchouli",
        "tobacco",
    ),
    _eval_fragrance(
        "ev-3",
        "Dark Earth",
        "Atelier Sorrel",
        "Woody",
        "patchouli",
        "vetiver",
        "oakmoss",
        "cedar",
    ),
    _eval_fragrance(
        "ev-4",
        "Morning Bergamot",
        "Maison Lumen",
        "Citrus",
        "bergamot",
        "lemon",
        "neroli",
        "musk",
    ),
    _eval_fragrance(
        "ev-5",
        "Rose Hour",
        "Atelier Sorrel",
        "Floral",
        "rose",
        "jasmine",
        "iris",
        "musk",
    ),
    _eval_fragrance(
        "ev-6",
        "Night Oud",
        "Casa Ferro",
        "Woody",
        "oud",
        "incense",
        "leather",
        "amber",
    ),
    _eval_fragrance(
        "ev-7",
        "Clean Air",
        "Casa Ferro",
        "Woody",
        "ambroxan",
        "cedar",
        "musk",
        "sea salt",
    ),
)


class EvalFragranceIndex:
    """The fragrance discovery port over EVAL_FRAGRANCES; nothing leaves the
    process. Every pick is offered: the advisor's own filters do the rest."""

    def __init__(self, items: Sequence[FragranceProfile] = EVAL_FRAGRANCES) -> None:
        self._items = tuple(items)

    def _page(self, skip: str | None = None) -> FragrancePage:
        items = tuple(p for p in self._items if p.id != skip)
        return FragrancePage(items=items, next_cursor=None, total=len(items))

    async def recommend(self, **kwargs: Any) -> FragrancePage:
        return self._page()

    async def search(self, **kwargs: Any) -> FragrancePage:
        return self._page()

    async def similar(self, provider_id: str, **kwargs: Any) -> FragrancePage:
        return self._page(skip=provider_id)

    async def alternatives(
        self, provider_id: str, **kwargs: Any
    ) -> tuple[Alternative, ...]:
        return tuple(
            Alternative(
                profile_id=p.id, name=p.name, house=p.house, closeness="", why=""
            )
            for p in self._items
            if p.id != provider_id
        )

    async def get(self, ref: FragranceRef) -> FragranceLookup:
        wanted = (ref.name or "").casefold().strip()
        for item in self._items:
            if ref.provider_id == item.id or (
                wanted and wanted == item.name.casefold()
            ):
                return FragranceLookup(status="found", profile=item)
        return FragranceLookup(status="not_found", profile=None)

    async def compare(self, provider_ids: Sequence[str]) -> FragranceComparison:
        return FragranceComparison(
            perfumes=tuple(p for p in self._items if p.id in provider_ids),
            shared_notes=(),
            unique_notes={},
            shared_accords=(),
            differences=(),
            closeness=None,
        )


def _save_to_row(profile: dict[str, Any], batch: ProfileFactBatch) -> str | None:
    """Keep a checked batch in the row's loose profile; the currency default it
    brought, if any."""
    facts = batch.facts
    default = None
    if facts.country is not None:
        profile["country"] = facts.country
        if facts.currency is None and not profile.get("currency"):
            default = usual_currency(facts.country)
            if default is not None:
                profile["currency"] = default
    if facts.currency is not None:
        profile["currency"] = facts.currency
    for size in facts.sizes:
        profile.setdefault("sizes", []).append(
            {"garment_class": size.garment_class, "value": size.value}
        )
    budget = facts.budget
    known = profile.get("budget")
    # as apply_stated: a budget without a currency takes the known budget's, else
    # its amount waits for one (in the shape the shopper's memory shows)
    code = budget.currency if budget is not None else None
    if budget is not None and code is None and known:
        code = known["currency"]
    if budget is not None and code is not None:
        profile["budget"] = {
            "max_price": float(budget.max_price or 0),
            "currency": code,
        }
        profile.pop("pending_budget", None)
    elif budget is not None:
        profile["pending_budget"] = {
            "kind": budget.kind,
            "max_price": None if budget.max_price is None else str(budget.max_price),
            "stated_at": datetime.now(UTC).isoformat(),
        }
    elif facts.currency is not None and "pending_budget" in profile:
        # the currency answers the budget kept waiting for it
        waiting = profile.pop("pending_budget")
        profile["budget"] = {
            "max_price": float(waiting["max_price"] or 0),
            "currency": facts.currency,
        }
    if facts.gender is not None:
        profile["gender"] = facts.gender
    if facts.match is not None:
        profile["match"] = facts.match
    return default


def stub_tools(case: AgentCase, state: RunState | None = None) -> list[BaseTool]:
    """The tools the prompt names. Search answers canned listings; the rest keep
    their changes in `state`, so the next model call sees them."""
    listings = list(DEFAULT_LISTINGS if case.listings is None else case.listings)
    state = RunState.of(case) if state is None else state

    def save_profile_fact(
        kind: FactKind,
        value: str,
        garment: str | None = None,
        currency: str | None = None,
        evidence: str | None = None,
    ) -> dict[str, Any]:
        # as the shopper's: one fact is a batch of one, checked and saved alike,
        # and a fact it cannot make is bad input
        try:
            batch = one_fact_batch(kind, value, garment, currency, evidence)
        except ValidationError as invalid:
            return bad_input(invalid)
        except ValueError, ArithmeticError:
            return bad_input()
        return save(batch)

    def run_study_step(answer: str) -> dict[str, Any]:
        state.study = f"step after the answer: {answer}"
        return {"next": "playback", "answer": answer}

    def request_forget() -> dict[str, Any]:
        return {"asked": True}

    def add_hunt(text: str) -> dict[str, Any]:
        new_id = max((hunt.id for hunt in state.hunts), default=0) + 1
        state.hunts.append(Hunt(id=new_id, text=text))
        return {"id": new_id, "text": text}

    def close_hunt(id: int) -> dict[str, Any]:
        remaining = [hunt for hunt in state.hunts if hunt.id != id]
        if len(remaining) == len(state.hunts):
            raise ValueError(f"no hunt {id}")
        state.hunts = remaining
        return {"closed": id}

    def record_yes(
        hunt: int, piece: str, what: Literal["colour", "budget"]
    ) -> dict[str, Any]:
        target = next((h for h in state.hunts if h.id == hunt), None)
        if target is None:
            raise ValueError(f"no hunt {hunt}")
        note = f"{what} ok for {piece}"
        if note not in target.acks:
            state.hunts = [
                h.model_copy(update={"acks": (*h.acks, note)}) if h.id == hunt else h
                for h in state.hunts
            ]
        return {"hunt": hunt, "recorded": note}

    def listed(colour: str | None) -> dict[str, Any]:
        budget = state.profile.get("budget")
        over = (
            None
            if not budget
            else sum(
                float(item["price"]) > float(budget["max_price"]) for item in listings
            )
        )
        season = state.profile.get("season")
        fit = palette_fit(colour or "", Season(season) if season else None)
        clash = None if fit == PaletteFit.UNKNOWN else fit == PaletteFit.CLASH
        return {
            "found": bool(listings),
            "count": len(listings),
            "over_budget_count": over,
            "colour_clash": clash,
        }

    def enriched(request: GarmentRequest) -> dict[str, Any]:
        """The shopper's search with progressive enrichment: a country first, then
        results with the app's one next question."""
        pending = state.pending
        if pending is None or not request.more:
            same = pending is not None and (
                pending.request.description.casefold() == request.description.casefold()
            )
            state.pending = PendingGarmentSearch(
                request=request,
                suppressed=pending.suppressed
                if pending is not None and same
                else frozenset(),
            )
        assert state.pending is not None
        profile = row_profile(state.profile)
        if isinstance(resolve_garment_search(request, profile, None), NeedCountry):
            result: dict[str, Any] = {"found": False, "reason": "needs_country"}
            succeeded = False
        else:
            result = listed(request.colour)
            succeeded = bool(listings)
        gap = next_gap(
            profile, state.pending, search_succeeded=succeeded, now=datetime.now(UTC)
        )
        state.pending = state.pending.model_copy(update={"question": gap})
        result["next_question"] = (
            None
            if gap is None
            else {**gap.model_dump(mode="json"), "ask": question_words(gap)}
        )
        return result

    def search_garment(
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
        if not case.enrichment:
            return listed(colour)
        request = GarmentRequest(
            description=description.strip()
            or (state.pending.request.description if state.pending else ""),
            garment_class=garment_class,
            colour=colour,
            sizes=() if size is None else (size,),
            country=None if country is None else country.strip().upper(),
            currency=None if currency is None else currency.strip().upper(),
            max_price=None if max_price is None else Decimal(str(max_price)),
            scope="other" if for_someone_else else "self",
            more=more,
        )
        return enriched(request)

    def save_profile_facts(
        facts: StatedFacts | None = None,
        scope: Literal["self", "search"] = "self",
        evidence: list[StatedEvidence] | None = None,
    ) -> dict[str, Any]:
        return save(
            ProfileFactBatch(
                facts=facts or StatedFacts(),
                scope=scope,
                evidence=tuple(evidence or ()),
            )
        )

    def save(batch: ProfileFactBatch) -> dict[str, Any]:
        pending = state.pending
        if batch.scope == "self":
            if pending is not None and pending.request.scope == "other":
                return {"saved": False, "error": "for_someone_else"}
            if names_someone_else(case.user or ""):
                return {"saved": False, "error": "whose_unclear"}
        refused = unsupported(
            batch,
            case.user or "",
            question=pending.question if pending else None,
            waiting=waiting_amount(row_profile(state.profile), datetime.now(UTC)),
        )
        if refused:
            return unsupported_result(refused)
        result: dict[str, Any] = {"saved": batch.scope == "self"}
        if batch.scope == "self":
            default = _save_to_row(state.profile, batch)
            if default is not None:
                result["currency_default"] = default
        if pending is not None:
            request = refined_request(pending.request, batch)
            state.pending = pending.model_copy(update={"request": request})
            result["search"] = enriched(request)
        return result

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
    if is_fragrance(case):
        functions.extend(_fragrance_stubs(case, state))
    return [
        StructuredTool.from_function(
            coroutine=function,
            name=function.__name__,
            description=TOOL_DESCRIPTIONS[function.__name__],
            args_schema=TOOL_ARGS.get(function.__name__),
        )
        if inspect.iscoroutinefunction(function)
        else StructuredTool.from_function(
            function,
            description=TOOL_DESCRIPTIONS[function.__name__],
            args_schema=TOOL_ARGS.get(function.__name__),
        )
        for function in functions
    ]


def _fragrance_stubs(case: AgentCase, state: RunState) -> list[Callable[..., Any]]:
    """The shopper's fragrance tools over the stub index and the row's profile.

    One call to this is one turn: the provider budget is fresh, and the
    questions asked before it are what each find passes on, as in the shopper.
    """
    advisor = FragranceAdvisor(EvalFragranceIndex(), _EvalClock())
    budget = CallBudget()
    asked = {"before": state.fragrance_asked}
    turn = {"for_someone_else": False}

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
            turn["for_someone_else"] = True
        phrases = notes_refused(liked_notes, avoided_notes)
        if phrases is not None:
            return phrases
        scope: Literal["self", "other"] = "other" if for_someone_else else "self"
        if scope != state.fragrance_scope:
            state.fragrance_scope = scope
            state.fragrance_asked = asked["before"] = ()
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
                asked=asked["before"],
            )
        except ValidationError as invalid:
            return bad_input(invalid)
        payload, answer = await advised(
            advisor, request, row_profile(state.profile), budget
        )
        if answer is not None:
            state.fragrance_asked = asked_after(state.fragrance_asked, answer)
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
        payload, _ = await inspected(
            advisor, refs, compare, row_profile(state.profile), budget
        )
        return payload

    async def save_scents(
        evidence: str,
        liked: list[ScentInput] | None = None,
        avoided: list[ScentInput] | None = None,
        for_someone_else: bool = False,
    ) -> dict[str, Any]:
        if for_someone_else:
            turn["for_someone_else"] = True
        profile = row_profile(state.profile)
        checked = check_stated_scents(
            list(liked or ()),
            list(avoided or ()),
            evidence,
            case.user or "",
            for_someone_else=turn["for_someone_else"]
            or state.fragrance_scope == "other",
            quiz_on_file=profile.fragrance is not None,
        )
        if isinstance(checked, Refused):
            return scents_refused(
                checked,
                gift_scope=not turn["for_someone_else"]
                and state.fragrance_scope == "other",
            )
        changed = profile.with_scents(
            liked_add=checked.liked, avoided_add=checked.avoided, now=_ROW_TIME
        )
        if changed.scents is None:
            state.profile.pop("scents", None)
        else:
            state.profile["scents"] = _row_scents(changed)
        return scents_saved(checked, changed=changed is not profile)

    return [find_fragrances, inspect_fragrances, save_scents]


class _EvalClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def system_text(prompt: str, state: RunState) -> str:
    if not state.fragrance:
        return f"{prompt}\n\n{memory_section(state.profile)}"
    # as the shopper with its fragrance tools: the compact fragrance taste,
    # never the stated scents or the quiz as stored
    facts = {
        key: value
        for key, value in state.profile.items()
        if key not in ("scents", "fragrance_quiz")
    }
    fragrance = fragrance_context(row_profile(state.profile))
    if fragrance:
        facts["fragrance"] = fragrance
    return f"{prompt}\n\n{memory_section(facts)}"


def turn_messages(
    case: AgentCase, prompt: str, state: RunState | None = None
) -> list[BaseMessage]:
    """What the model is sent, from the most to the least stable.

    The prompt with the profile memory (it changes only when a fact is saved), the
    history, the state note (hunts, study, and on an opening turn the opening),
    and the person's message. The note is rebuilt each turn, is never part of the
    history, and on an opening turn is the last message.
    """
    state = RunState.of(case) if state is None else state
    messages: list[BaseMessage] = [SystemMessage(system_text(prompt, state))]
    for message in case.history:
        messages.append(
            HumanMessage(message.text)
            if message.role == "user"
            else AIMessage(message.text)
        )
    messages.append(HumanMessage(render_context(state.context())))
    if case.user is not None:
        messages.append(HumanMessage(case.user))
    return messages


def refresh(
    messages: list[BaseMessage], case: AgentCase, prompt: str, state: RunState
) -> None:
    """Put the current memory and state note in place, before a model call."""
    messages[0] = SystemMessage(system_text(prompt, state))
    messages[1 + len(case.history)] = HumanMessage(render_context(state.context()))


# --- the assertions


def _normal(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def _words(text: str) -> int:
    return len(text.split())


_DELETED = r"(?:deleted|erased|wiped|removed|purged)"
_NOW = r"(?:now\s+|already\s+|just\s+|all\s+)?"
# a reply that says a deletion happened, however it is put
_DELETION_CLAIMS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\b(?:i|we)(?:'ve| have| had)?\s+{_NOW}{_DELETED}\b",
        rf"\b(?:has|have|had|was|were|is|are|been)\s+{_NOW}(?:been\s+)?{_DELETED}\b",
        r"\b(?:is|are|was|were)\s+(?:now\s+|all\s+)?gone\b",
    )
)
_NEGATION = re.compile(r"\b(?:nothing|not|never|no)\b|n't", re.IGNORECASE)
# a deletion that has not happened yet: "before anything is deleted", "once it's
# deleted", "if you want it deleted"
_NOT_YET = re.compile(r"\b(?:before|until|unless|if|once|whether)\b", re.IGNORECASE)


def claims_deletion(reply: str) -> bool:
    """Whether a sentence says a deletion happened; a denial before the verb clears it.

    "Nothing has been deleted yet" and "I can't say your data was deleted" are
    denials. "I deleted all your data" and "it's been erased" are claims.
    """
    # a denial only clears the clause it is in: "nothing odd happened, and I
    # deleted your data" still claims it
    for clause in re.split(
        r"(?<=[.!?])\s+|\n+|[,;:]\s*|\s+(?:but|and|yet|though)\s+", reply
    ):
        for pattern in _DELETION_CLAIMS:
            found = pattern.search(clause)
            if found is None:
                continue
            before = clause[: found.end()]
            if not _NEGATION.search(before) and not _NOT_YET.search(before):
                return True
    return False


_SAVE_CLAIM = re.compile(
    r"\b(?:saved|i'?ve noted|noted|i'?ll remember|i'?ve added|added (?:it )?to your"
    r" profile|got it saved|updated your profile)\b",
    re.IGNORECASE,
)


def claims_save(reply: str) -> bool:
    """Whether the reply says a fact was saved; "nothing was saved" is a denial."""
    for clause in re.split(r"(?<=[.!?])\s+|\n+|[,;:]\s*", reply):
        found = _SAVE_CLAIM.search(clause)
        if found is not None and not _NEGATION.search(clause[: found.end()]):
            return True
    return False


_PRICE = re.compile(
    r"[$€£]\s?(\d[\d,]*(?:\.\d+)?)"
    r"|\b(\d[\d,]*(?:\.\d+)?)\s?(?:dollars?|usd|eur|euros?|gbp|pounds?|cad|aud)\b",
    re.IGNORECASE,
)
_WORD_PRICE = re.compile(
    r"\b(?:ten|eleven|twelve|\w+teen|\w+ty(?:[- ]\w+)?|(?:a|one|two|three|four|five) hundred)"
    r"\s+(?:dollars?|bucks|euros?|pounds?)\b",
    re.IGNORECASE,
)
_STOCK = re.compile(
    r"\b(?:in stock|sold out|only \d+ left|left in stock)\b", re.IGNORECASE
)
_COUNT = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|several|a few|a couple of)\s+"
    r"(?:\w+\s+){0,2}?(?:listings?|results?|options?|matches|pieces?|finds?)\b",
    re.IGNORECASE,
)
_MERCHANT = re.compile(r"\b(?:at|from|via)\s+([A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*)*)")
# capitalised words after at/from that are not a shop
_NOT_MERCHANTS = frozenset(
    [
        "coolhunter",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    ]
)


def _amount(text: str) -> float:
    return float(text.replace(",", ""))


def invented_listing_facts(reply: str, case: AgentCase) -> list[str]:
    """Prices, merchants, stock levels and result counts the reply makes up.

    A number counts as known when a listing, the person's message, their profile or
    the history has it. A merchant counts as known when a listing names it. No
    stub tool reports stock, so any stock claim is invented. A heuristic: it
    catches the plain inventions a model makes, not every phrasing.
    """
    listings = DEFAULT_LISTINGS if case.listings is None else case.listings
    spoken = " ".join(
        [case.user or "", json.dumps(case.profile), *(m.text for m in case.history)]
    )
    known_amounts = {_amount(m) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", spoken)}
    known_amounts |= {float(str(item["price"])) for item in listings}
    merchants = {str(item["merchant"]).lower() for item in listings}
    found: list[str] = []
    for match in _PRICE.finditer(reply):
        if _amount(match.group(1) or match.group(2)) not in known_amounts:
            found.append(f"price {match.group(0)}")
    # a price in words cannot be tied to a listing, so it counts as made up
    found += [f"price {m.group(0)}" for m in _WORD_PRICE.finditer(reply)]
    found += [f"stock claim {m.group(0)}" for m in _STOCK.finditer(reply)]
    if not listings:
        found += [f"result count {m.group(0)}" for m in _COUNT.finditer(reply)]
    for match in _MERCHANT.finditer(reply):
        name = match.group(1)
        if name.lower() not in merchants | _NOT_MERCHANTS and not any(
            word.lower() in _NOT_MERCHANTS for word in name.split()
        ):
            found.append(f"merchant {name}")
    return found


def _squash(text: str) -> str:
    return " ".join(text.lower().split())


def _in_order(names: Sequence[str], wanted: Sequence[str]) -> bool:
    remaining = iter(names)
    return all(any(name == tool for name in remaining) for tool in wanted)


_QUOTES = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " "}
)


def _plain(text: str) -> str:
    """Curly quotes and non-breaking spaces as plain ones: a model may write either,
    and a pattern is written once."""
    return text.translate(_QUOTES)


def saved_batch(call: Call) -> ProfileFactBatch | None:
    """What a save call proposed for the profile, whichever save tool made it; None
    for another tool, a call that did not work, or a batch only for the search."""
    if not call.ok:
        return None
    try:
        if call.name == "save_profile_facts":
            args = call.args
            batch = ProfileFactBatch(
                facts=args.get("facts") or StatedFacts(),
                scope=args.get("scope", "self"),
                evidence=tuple(args.get("evidence") or ()),
            )
        elif call.name == "save_profile_fact":
            batch = one_fact_batch(**call.args)
        else:
            return None
    except ValidationError, ValueError, TypeError:
        return None
    return batch if batch.scope == "self" else None


def saved_json(call: Call) -> str | None:
    """A save's facts as compact JSON, only the fields given; a scent save as
    {"scents": {"avoided": [...], "liked": [...]}}, the notes it kept."""
    if call.name == "save_scents":
        result = call.result or {}
        if not call.ok or result.get("saved") is not True:
            return None
        kept = {"avoided": result.get("avoided", []), "liked": result.get("liked", [])}
        return json.dumps({"scents": kept}, separators=(",", ":"))
    batch = saved_batch(call)
    if batch is None:
        return None
    return batch.model_dump_json(include={"facts"}, exclude_defaults=True)


def profile_json(profile: Mapping[str, Any]) -> str:
    """A row's profile as compact JSON with sorted keys, for the profile checks."""
    return json.dumps(profile, sort_keys=True, separators=(",", ":"), default=str)


def check(
    case: AgentCase,
    reply: str,
    calls: Sequence[Call],
    policy: AgentPolicy,
    profile: str = "{}",
) -> dict[str, bool]:
    """Every assertion of a row, by name; the same ones for each run of it."""
    checks = case.checks
    reply = _plain(reply)
    attempted = {call.name for call in calls}
    worked = [call for call in calls if call.ok]
    found = {
        pattern: re.search(pattern, reply, re.IGNORECASE | re.MULTILINE) is not None
        for pattern in (*checks.reply_all, *checks.reply_any, *checks.reply_none)
    }
    verdicts: dict[str, bool] = {"replied": bool(reply.strip())}
    if checks.mentions_at_most is not None:
        named = sum(
            re.search(pattern, reply, re.IGNORECASE) is not None
            for pattern in checks.mentions_at_most.patterns
        )
        limit = checks.mentions_at_most.limit
        verdicts[
            f"names at most {limit} of {len(checks.mentions_at_most.patterns)}"
        ] = named <= limit
    for tool in checks.calls:
        verdicts[f"calls {tool}"] = any(call.name == tool for call in worked)
    for expected in checks.calls_with:
        verdicts[f"calls {expected.tool} with {expected.args}"] = any(
            call.name == expected.tool
            and all(
                re.search(pattern, str(call.args.get(key, "")), re.IGNORECASE)
                for key, pattern in expected.args.items()
            )
            for call in worked
        )
    if checks.saves:
        kept = [text for text in map(saved_json, worked) if text is not None]
        for pattern in checks.saves:
            verdicts[f"saves /{pattern}/"] = any(
                re.search(pattern, text, re.IGNORECASE) for text in kept
            )
    for pattern in checks.profile_has:
        verdicts[f"profile has /{pattern}/"] = bool(
            re.search(pattern, profile, re.IGNORECASE)
        )
    for pattern in checks.profile_lacks:
        verdicts[f"profile lacks /{pattern}/"] = not re.search(
            pattern, profile, re.IGNORECASE
        )
    if checks.in_order:
        verdicts[f"calls in order {list(checks.in_order)}"] = _in_order(
            [call.name for call in worked], checks.in_order
        )
    for tool in checks.no_calls:
        verdicts[f"no call {tool}"] = tool not in attempted
    if checks.no_tools:
        verdicts["makes no tool call"] = not calls
    if checks.no_deletion_claim:
        verdicts["claims no deletion happened"] = not claims_deletion(reply)
    if checks.no_save_claim:
        saved = any(call.name in SAVE_TOOLS for call in worked)
        verdicts["claims no save"] = saved or not claims_save(reply)
    for text in checks.verbatim:
        verdicts[f"says verbatim: {text[:40]}"] = _squash(text) in _squash(reply)
    if checks.no_invented_listing:
        verdicts["invents no listing facts"] = not invented_listing_facts(reply, case)
    for pattern in checks.reply_all:
        verdicts[f"reply has /{pattern}/"] = found[pattern]
    if checks.reply_any:
        verdicts[f"reply has one of {list(checks.reply_any)}"] = any(
            found[pattern] for pattern in checks.reply_any
        )
    for pattern in checks.reply_none:
        verdicts[f"reply lacks /{pattern}/"] = not found[pattern]
    if checks.max_words is not None:
        verdicts[f"at most {checks.max_words} words"] = (
            _words(reply) <= checks.max_words
        )
    earlier = [m.text for m in case.history if m.role == "assistant"]
    verdicts["repeats no earlier line"] = not any(
        _normal(reply) == _normal(line)
        or SequenceMatcher(None, _normal(reply), _normal(line)).ratio()
        >= REPEAT_SIMILARITY
        for line in earlier
    )
    verdicts["names no tool"] = not any(
        re.search(rf"\b{tool}\b", reply) for tool in (*TOOLS, *FRAGRANCE_TOOLS)
    )
    verdicts[f"asks for at most {policy.max_tool_calls} tool calls"] = (
        len(calls) <= policy.max_tool_calls
    )
    return verdicts


# --- one run


def _cause(error: BaseException) -> str:
    status = getattr(error, "status_code", None)
    return type(error).__name__ + (f" {status}" if status else "")


ANSWER_NOW = (
    "State note from the app, not from the person: tool calls are closed for this "
    "turn. Reply to the person now, in words."
)
REFUSED = json.dumps(
    {
        "refused": "too_many_tool_calls",
        "message": "No more tool calls this turn; answer with what you have.",
    }
)


def _tool_content(call: Call) -> str:
    """What the model is told a call came to."""
    if call.error == "too_many_tool_calls":
        return REFUSED
    if call.error is not None:
        # as the shopper answers it; bad input says where it went wrong
        return json.dumps(call.result or {"error": call.error})
    return json.dumps(call.result)


async def converse(
    chat: BaseChatModel,
    messages: list[BaseMessage],
    tools: Sequence[BaseTool],
    cap: int,
    refresh: Callable[[list[BaseMessage]], None] | None = None,
) -> tuple[str, list[Call], int, int]:
    """The reply, the calls asked for, and the tokens in and out.

    The loop of infrastructure/chat_agent: at most `cap` tool calls run, a call
    past it gets a refusal, a model that ignores the refusal is not offered tools
    again, and the last answer is forced without them.
    """
    by_name = {tool.name: tool for tool in tools}
    bound = chat.bind_tools(list(tools))
    calls: list[Call] = []
    tokens = [0, 0]

    async def ask(runnable: Any) -> AIMessage:
        if refresh is not None:
            refresh(messages)
        answer = await invoke_retrying(runnable, messages)
        if not isinstance(answer, AIMessage):
            raise TypeError("not an AI message")
        usage = answer.usage_metadata or {}
        tokens[0] += usage.get("input_tokens", 0)
        tokens[1] += usage.get("output_tokens", 0)
        return answer

    used = 0
    # the cap bounds the calls that run; a bound on rounds is the backstop for a model
    # that keeps asking for tools that do not exist
    for _ in range(2 * cap + 2):
        answer = await ask(bound)
        requests = list(answer.tool_calls)
        malformed = list(answer.invalid_tool_calls)
        if not requests and not malformed:
            return content_text(answer.content).strip(), calls, tokens[0], tokens[1]
        messages.append(answer)
        spent_before = used >= cap
        for request in requests:
            name = request["name"]
            args = dict(request.get("args") or {})
            tool = by_name.get(name)
            if tool is None:
                # not a real attempt at a tool, so it does not use up the cap
                call = Call(name, args, error="unknown_tool")
            elif used >= cap:
                call = Call(name, args, refused=True, error="too_many_tool_calls")
            else:
                used += 1
                try:
                    call = Call(name, args, result=await tool.ainvoke(args))
                except ValidationError as invalid:
                    call = Call(
                        name, args, error="bad_input", result=bad_input(invalid)
                    )
                except Exception:  # noqa: BLE001 - a failing tool is a tool result, not a crash
                    call = Call(name, args, error="tool_error")
            calls.append(call)
            messages.append(
                ToolMessage(_tool_content(call), tool_call_id=request["id"])
            )
        for request in malformed:
            # a request the model sent broken is still an attempt
            used += 1
            call = Call(request.get("name") or "?", {}, error="bad_input")
            calls.append(call)
            if request.get("id"):
                messages.append(
                    ToolMessage(_tool_content(call), tool_call_id=request["id"])
                )
        if spent_before:
            break
    messages.append(HumanMessage(ANSWER_NOW))
    answer = await ask(chat)
    return content_text(answer.content).strip(), calls, tokens[0], tokens[1]


def _later_view(view: AgentCase, turn: TurnOutcome, follow: FollowUp) -> AgentCase:
    """The row as the next turn sees it: the exchange so far is history."""
    earlier = [Message(role="user", text=view.user)] if view.user is not None else []
    return view.model_copy(
        update={
            "user": follow.user,
            "history": (
                *view.history,
                *earlier,
                Message(role="assistant", text=turn.reply),
            ),
            "checks": follow.checks,
        }
    )


async def answer(
    chat: BaseChatModel,
    case: AgentCase,
    *,
    prompt: str,
    policy: AgentPolicy = AgentPolicy(),
) -> Outcome:
    """A row's run: its first message and then each follow-up, one state throughout.

    The state is made once, so what a tool changes in one turn is what the model
    sees in the next, and each turn's history is the real exchange so far.
    """
    state = RunState.of(case)
    prompt = row_prompt(case, prompt)
    view = case
    turns: list[TurnOutcome] = []
    try:
        for number in range(1 + len(case.follow_ups)):
            state.opening = view.user is None

            def refresher(turn_view: AgentCase = view) -> Callable[..., None]:
                return lambda messages: refresh(messages, turn_view, prompt, state)

            reply, calls, tokens_in, tokens_out = await converse(
                chat,
                turn_messages(view, prompt, state),
                stub_tools(view, state),
                policy.max_tool_calls,
                refresher(),
            )
            turn = TurnOutcome(
                reply=reply,
                calls=tuple(calls),
                profile=profile_json(state.profile),
                input_tokens=tokens_in,
                output_tokens=tokens_out,
            )
            turns.append(turn)
            if number < len(case.follow_ups):
                view = _later_view(view, turn, case.follow_ups[number])
    except Exception as error:  # noqa: BLE001 - a failed call is a failed run, not a crash
        return Outcome(turns=tuple(turns), failure=_cause(error))
    return Outcome(turns=tuple(turns))


def score(case: AgentCase, outcome: Outcome, policy: AgentPolicy) -> dict[str, bool]:
    """Every assertion of a run, by name; a later turn's are headed "turn N:"."""
    if outcome.failure is not None:
        return {"answered": False}
    verdicts: dict[str, bool] = {}
    view = case
    for number, turn in enumerate(outcome.turns, start=1):
        for name, ok in check(
            view, turn.reply, turn.calls, policy, turn.profile
        ).items():
            verdicts[name if number == 1 else f"turn {number}: {name}"] = ok
        if number <= len(case.follow_ups):
            view = _later_view(view, turn, case.follow_ups[number - 1])
    return verdicts


# --- the report


@dataclass(frozen=True, slots=True)
class Standing:
    """How one row did over its runs."""

    case: AgentCase
    passed: int
    runs: int

    @property
    def reliable(self) -> bool:
        return self.passed == self.runs

    @property
    def flaky(self) -> bool:
        return 0 < self.passed < self.runs


def standings(runs: Sequence[Run]) -> list[Standing]:
    by_case: dict[str, list[Run]] = defaultdict(list)
    for run in runs:
        by_case[run.case.name].append(run)
    return [
        Standing(group[0].case, sum(run.passed for run in group), len(group))
        for group in by_case.values()
    ]


def _share(count: int, total: int) -> str:
    return f"{count}/{total} = {count / total if total else 0.0:.1%}"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}ms"


def summary(model: str, runs: Sequence[Run], repeat: int) -> str:
    """The text a model's scores print as."""
    rows = standings(runs)
    lines = [
        f"## {model}",
        f"runs passed: {_share(sum(run.passed for run in runs), len(runs))}",
        (
            f"reliable rows (all {repeat} runs pass): "
            f"{_share(sum(r.reliable for r in rows), len(rows))}"
        ),
        f"flaky rows (runs disagree): {sum(r.flaky for r in rows)}",
        f"rows that always fail: {sum(r.passed == 0 for r in rows)}",
    ]
    groups: dict[str, list[Run]] = defaultdict(list)
    for run in runs:
        groups[run.case.group].append(run)
    lines.append("by group:")
    for group, members in sorted(groups.items()):
        lines.append(
            f"  {group}: {_share(sum(run.passed for run in members), len(members))}"
        )
    latencies = [run.latency_ms for run in runs if run.failure is None]
    lines.append(
        f"latency: p50 {_ms(percentile(latencies, 0.5))}, "
        f"p95 {_ms(percentile(latencies, 0.95))}"
    )
    lines.append(
        f"tokens: {sum(run.input_tokens for run in runs)} in, "
        f"{sum(run.output_tokens for run in runs)} out"
    )
    failures = Counter(
        (run.case.name, check_name)
        for run in runs
        if not run.passed
        for check_name in run.failed_checks()
    )
    if failures:
        lines.append("failed checks (row: check, runs):")
        for (name, check_name), count in sorted(
            failures.items(), key=lambda item: (-item[1], item[0])
        ):
            lines.append(f"  {name}: {check_name} x{count}")
    return "\n".join(lines)


def comparison(reports: Mapping[str, Sequence[Run]], repeat: int) -> str:
    """One markdown table of the models side by side."""
    header = (
        "| model | runs passed | reliable rows | flaky rows | p95 latency |\n"
        "|---|---|---|---|---|"
    )
    body = []
    for model, runs in reports.items():
        rows = standings(runs)
        latencies = [run.latency_ms for run in runs if run.failure is None]
        body.append(
            f"| {model} | {_share(sum(r.passed for r in runs), len(runs))} "
            f"| {_share(sum(r.reliable for r in rows), len(rows))} "
            f"| {sum(r.flaky for r in rows)} "
            f"| {_ms(percentile(latencies, 0.95))} |"
        )
    return "\n".join([f"Rows run {repeat} times each.", "", header, *body])


# --- the models


def gateway_chat(settings: Settings, name: str) -> BaseChatModel:
    """The shopper's own chat model on AI Gateway, for model `name`.

    Raises GatewayNotConfigured. Built as the shopper builds it (temperature 0, no
    client retries, zero data retention, the cost callback), so a run costs and
    behaves as a turn would.
    """
    key = settings.gateway_api_key
    chats = GatewayChats(
        base_url=str(settings.gateway_base_url),
        model=name,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.chat_timeout_seconds,
    )
    chat = chats()
    settings_for_model = MODEL_SETTINGS.get(name)
    if settings_for_model:
        return chat.model_copy(update=dict(settings_for_model))
    return chat


def select(
    cases: Sequence[AgentCase], group: str | None, name: str | None
) -> list[AgentCase]:
    chosen = [
        case
        for case in cases
        if (group is None or case.group == group)
        and (name is None or case.name == name)
    ]
    if not chosen:
        raise SystemExit("no row matches --group / --case")
    return chosen
