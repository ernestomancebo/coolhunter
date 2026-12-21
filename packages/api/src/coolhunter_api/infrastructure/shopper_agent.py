"""The model-led shopper: one model, a few tools, one conversation per person (ADR 0016).

A LangGraph with a model node and a tools node in a loop, compiled with the Postgres
checkpointer, the thread being the person's user_key, so the conversation outlives
the app's restarts and is one conversation per person. What lasts is held in two
fields: the real turns (the person's words and the shopper's replies, never tool
traffic or notes) and a summary of the older ones. The profile, the hunts and the
study step are not history: they are read from their stores and rebuilt into the
memory section and the state note before every model call.

The tools wrap the app's use cases. The model sees counts and states, never a
listing, price or shop: cards are built from the search's results by the entrypoint
(ADR 0017). "Forget me", the selfie and the study's own questions stay code gates
outside this graph.
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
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
from pydantic import ValidationError

from coolhunter_api.application.agent_context import (
    OPENING,
    Turn,
    compact,
    memory_section,
    render_context,
    render_summary,
)
from coolhunter_api.application.facts import apply_stated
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
from coolhunter_api.application.ports import (
    Clock,
    HuntNotFound,
    HuntStore,
    ProfileStore,
    ShopperReply,
    StatedBudget,
    StatedFacts,
    StatedMeasurements,
    StatedSize,
)
from coolhunter_api.application.search_checks import colour_clash, over_budget_count
from coolhunter_api.domain.catalog import GarmentRequest
from coolhunter_api.domain.hunt import HuntRejected
from coolhunter_api.domain.profile import Profile
from coolhunter_api.infrastructure.llm_guard import content_text, invoke_retrying
from coolhunter_api.platform.errors import ChatFailed, UpstreamError

_log = structlog.get_logger(__name__)

PROMPT_NAME = "shopper-agent"


def prompt_version(prompt: str) -> str:
    """A short hash of the prompt text: the version a trace names until the prompt
    is versioned in Logfire."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


PROMPT_FILE = Path(__file__).resolve().parents[1] / "application" / "agent_prompt.txt"
# said when no model answered with text (a tool-only or empty answer)
NO_REPLY = "Sorry, I lost my train of thought. Could you say that again?"
SUMMARY_ASK = (
    "Summarise this earlier conversation between a personal shopper and one person "
    "in at most 120 words: what they are shopping for, what they decided and what "
    "they asked to be left alone. No sizes, budgets or colour season: those are "
    "kept elsewhere. Plain text only."
)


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


class AgentState(TypedDict, total=False):
    # kept between turns, by the checkpointer
    turns: list[dict[str, str]]
    summary: str | None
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


class ShopperTools:
    """The tools of one turn, over the app's stores and use cases."""

    def __init__(
        self,
        profiles: ProfileStore,
        hunts: HuntStore,
        find_products: FindProducts | None,
        study_begin: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._profiles = profiles
        self._hunts = hunts
        self._find = find_products
        self._study_begin = study_begin

    @property
    def can_search(self) -> bool:
        return self._find is not None

    def build(self, ctx: TurnContext) -> list[BaseTool]:
        profiles, hunts = self._profiles, self._hunts

        async def save_profile_fact(
            kind: Literal[
                "size",
                "budget",
                "match",
                "country",
                "measurement",
                "gender",
                "currency",
            ],
            value: str,
            garment: str | None = None,
            currency: str | None = None,
        ) -> dict[str, Any]:
            """Save one profile fact the person stated.

            kind size: value is the size, garment its class, exactly one of bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear or scarf/tie.
            kind budget: value is the maximum amount, currency its ISO 4217 code.
            kind match: value is exact or style. kind country: value is the two-letter
            code. kind measurement: garment is height, chest, waist, hips or inseam
            and value the number in centimetres. kind gender: value is female, male or
            non-binary, only the person's own, never for a gift or someone else. kind currency: value is the ISO 4217 code they want prices in.
            A letter size (M) and a number size (42) of one class are both kept.
            """
            stated = _stated(kind, value, garment, currency)
            ctx.profile = await profiles.mutate(
                ctx.user_key, lambda latest: apply_stated(latest, stated, ctx.now)
            )
            return {"saved": True, "kind": kind}

        async def run_study_step(answer: str) -> dict[str, Any]:
            """Start the colour study when the person asks for it; its questions and
            the selfie are handled by the app itself."""
            if self._study_begin is None:
                return {"started": False, "reason": "unavailable"}
            turn = await self._study_begin(ctx.user_key, answer)
            ctx.study = turn
            return {"started": True, "next": turn.text}

        async def request_forget() -> dict[str, Any]:
            """Ask whether to delete everything about the person, when they ask to be
            forgotten, deleted or wiped. This deletes nothing: reply with one short
            question asking them to confirm, and stop. The app deletes only on
            their next message, when it reads a clear yes."""
            await profiles.mutate(
                ctx.user_key,
                lambda latest: latest.ask_to_forget(ctx.now, ctx.conversation_id),
            )
            return {"asked": True}

        async def add_hunt(text: str) -> dict[str, Any]:
            """Add a hunt to the person's list, after they asked or agreed."""
            hunt = await hunts.add(ctx.user_key, text, ctx.now)
            return {"id": hunt.id, "text": hunt.text}

        async def close_hunt(id: int) -> dict[str, Any]:
            """Close a hunt."""
            await hunts.close(ctx.user_key, id)
            return {"closed": id}

        async def record_yes(
            hunt: int, piece: str, what: Literal["colour", "budget"]
        ) -> dict[str, Any]:
            """Record that the person said yes to a colour or budget clash, for one
            piece or search of a hunt."""
            done = await hunts.acknowledge(ctx.user_key, hunt, piece, what)
            return {"hunt": hunt, "recorded": done.acks[-1] if done.acks else None}

        async def search_garment(
            description: str,
            colour: str | None = None,
            garment_class: str | None = None,
            more: bool = False,
            department: Literal["mens", "womens", "any", "unisex"] | None = None,
            size: str | None = None,
            country: str | None = None,
            currency: str | None = None,
            max_price: float | None = None,
            for_someone_else: bool = False,
        ) -> dict[str, Any]:
            """Search shopping listings for one garment described in words; pass the
            colour asked for in `colour` too, and the garment's class in
            `garment_class` (one of bag, belt, footwear, outer, dress, sunglasses,
            pants, top, shorts, skirt, headwear or scarf/tie) so their saved size
            for it is used. Pass only what the person said for this search: `department`
            (mens, womens, any or unisex), `size`, `country` (a two-letter code they
            ship to), `currency` and `max_price` (a three-letter code and the amount
            of a price cap; a cap needs its currency), and `for_someone_else` when
            it is for another person, so none of the person's own size, department
            or budget is used. The app shows the results as cards by
            itself. You get how many were found, over_budget_count (how many cost
            more than the person's budget, null when unknown) and colour_clash (true
            when the colour asked is outside their colour season's palette, null when
            unknown). When nothing is found you get a reason: needs_country (ask
            which country they shop in, save it with save_profile_fact, then run
            the same search again at once), needs_description (ask what they
            want), no_results (say nothing matched and offer to change the
            search), none_matched_exclusions (none of the results read so far
            avoid what they ruled out but more exist: say so and offer to look
            further with more), no_more (nothing further to show), busy (the shops did not
            answer: say so once and offer to try again), search_unavailable
            (search is switched off: say so plainly, do not retry), needs_currency
            (a price cap came without a currency: ask which one, then run the same
            search again)."""
            if self._find is None:
                return {"found": False, "reason": "search_unavailable"}
            profile = await profiles.load(ctx.user_key)
            try:
                words = description.strip() or garment_words(colour, "", garment_class)
                if not words and not (more and ctx.last_search is not None):
                    return {"found": False, "reason": "needs_description"}
                request = GarmentRequest(
                    description=words,
                    garment_class=garment_class,
                    colour=colour,
                    department=department,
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
            try:
                found = await self._find(request, profile, ctx.last_search)
            except UpstreamError as error:
                _log.warning("catalog_search_failed", error_type=type(error).__name__)
                return {"found": False, "reason": "busy"}
            match found:
                case Results():
                    ctx.searches.append(found)
                    ctx.last_search = found.search
                    return {
                        "found": True,
                        "count": len(found.items),
                        "over_budget_count": over_budget_count(
                            found.shown, profile.budget
                        ),
                        "colour_clash": colour_clash(colour, profile.colour),
                    }
                case NoResults():
                    ctx.searches.append(found)
                    ctx.last_search = found.search
                    if found.excluded_only:
                        return {"found": False, "reason": "none_matched_exclusions"}
                    return {"found": False, "reason": "no_results"}
                case NeedCountry():
                    return {"found": False, "reason": "needs_country"}
                case NeedQuery():
                    return {"found": False, "reason": "needs_description"}
                case NeedCurrency():
                    return {"found": False, "reason": "needs_currency"}
                case Exhausted():
                    return {"found": False, "reason": "no_more"}
                case Busy():
                    return {"found": False, "reason": "busy"}

        functions: list[Callable[..., Any]] = [
            save_profile_fact,
            run_study_step,
            request_forget,
            add_hunt,
            close_hunt,
            record_yes,
            search_garment,
        ]
        return [
            StructuredTool.from_function(coroutine=function, name=function.__name__)
            for function in functions
        ]


def _stated(
    kind: str, value: str, garment: str | None, currency: str | None
) -> StatedFacts:
    """The StatedFacts for one tool call; a ValueError or ValidationError refuses it."""
    match kind:
        case "size":
            if not garment:
                raise ValueError("a size needs its garment class")
            return StatedFacts(
                sizes=(StatedSize(garment_class=garment.strip().lower(), value=value),)
            )
        case "budget":
            if not currency:
                raise ValueError("a budget needs its currency code")
            return StatedFacts(
                budget=StatedBudget(
                    kind="max_price",
                    max_price=Decimal(value),
                    currency=currency.upper(),
                )
            )
        case "match":
            if value not in ("exact", "style"):
                raise ValueError("match is exact or style")
            return StatedFacts(match=value)  # type: ignore[arg-type]
        case "country":
            return StatedFacts(country=value.upper())
        case "gender":
            return StatedFacts(gender=value.strip().lower())  # type: ignore[arg-type]
        case "currency":
            return StatedFacts(currency=value.strip().upper())
        case "measurement":
            fields = {
                "height": "height_cm",
                "chest": "chest_cm",
                "waist": "waist_cm",
                "hips": "hips_cm",
                "inseam": "inseam_cm",
            }
            if garment not in fields:
                raise ValueError("name the measurement")
            return StatedFacts(
                measurements=StatedMeasurements(**{fields[garment]: Decimal(value)})
            )
    raise ValueError("unknown kind")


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
    ) -> None:
        self._chat = chat
        self._profiles = profiles
        self._hunts = hunts
        self._clock = clock
        self._tools = ShopperTools(profiles, hunts, find_products, study_begin)
        self._prompt = prompt if prompt is not None else PROMPT_FILE.read_text("utf-8")
        self.prompt_version = prompt_version(self._prompt)
        self._window = window_tokens
        self._cap = max_tool_calls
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
        return {
            "turns": [{"role": t.role, "text": t.text} for t in folded.turns],
            "summary": folded.summary,
            "system": self._system(profile),
            "context_note": self._note(open_hunts, state.get("text", "")),
            "scratch": [],
            "calls": 0,
            "rounds": 0,
        }

    def _system(self, profile: Profile) -> str:
        # Quiz results are not for the model: no feature uses them yet and the
        # privacy notice does not list them among what providers see
        facts = profile.model_dump(mode="json", exclude={"personal_style", "fragrance"})
        return f"{self._prompt}\n\n{memory_section(facts)}"

    def _note(self, hunts: Sequence[Any], text: str) -> str:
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

    def _messages(self, state: AgentState) -> list[BaseMessage]:
        messages: list[BaseMessage] = [SystemMessage(state["system"])]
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
            answer = await invoke_retrying(chat, self._messages(state))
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
        except ValidationError, ValueError, ArithmeticError:
            return {"error": "bad_input"}
        except UpstreamError:
            return {"error": "store_unavailable"}
        except Exception:  # noqa: BLE001 - a failing tool is a tool result, not a crash
            _log.warning("agent_tool_failed")
            return {"error": "tool_error"}

    async def _finish(self, state: AgentState) -> AgentState:
        last = state["scratch"][-1]
        reply = content_text(last.content).strip() or NO_REPLY
        turns = list(state.get("turns", []))
        if state.get("text"):
            turns.append({"role": "user", "text": state["text"]})
        turns.append({"role": "assistant", "text": reply})
        return {"turns": turns, "reply": reply, "scratch": []}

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
        )
