"""MatchOutfit as a LangGraph graph (ADR 0003): the use cases hold the logic.

find -> describe (Send per chosen garment) -> reserve -> search (Send per distinct
search key) -> pair -> refine (Send per garment and its search) -> report.

With a DescribePeople, the find node also describes each person once from their
person crop, while it still holds the photo, and only the garments that path left
undescribed are sent to describe.

The report is the one MatchOutfit returns for the same inputs: same notes, same
order, same guard. The state holds garments, descriptions, searches and notes, never
image bytes: the find node overwrites the photo with None. The graph compiles
without a checkpointer, so nothing of a run outlives it. Concurrency is capped by
a semaphore the find node creates, so each run gets its own on its own loop.
"""

import asyncio
import operator
from collections.abc import Awaitable, Sequence
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.describe_people import DescribePeople
from coolhunter_api.application.find_garments import FindGarments, Found
from coolhunter_api.application.garment_notes import failure_notes, skip_notes
from coolhunter_api.application.match_outfit import (
    assemble_report,
    gather_garments,
    group_by_search_key,
)
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings, pick_for_search
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.listing import Listing, Search
from coolhunter_api.domain.match import Match, MatchReport, Versions
from coolhunter_api.domain.photo import Photo


class MatchInput(TypedDict):
    photo: Photo


class MatchOutput(TypedDict):
    report: MatchReport


class MatchState(TypedDict, total=False):
    photo: Photo | None
    gate: asyncio.Semaphore
    found: Found
    garments: list[Garment]
    chosen: list[Garment]
    to_describe: list[Garment]
    groups: dict[str, list[Garment]]
    # written by parallel branches: merged by key, never overwritten wholesale
    descriptions: Annotated[dict[str, Description], operator.or_]
    searches: Annotated[dict[str, Search], operator.or_]
    ranked: Annotated[dict[str, tuple[Match, ...]], operator.or_]
    notes: Annotated[dict[str, str], operator.or_]
    report: MatchReport


class DescribeTask(TypedDict):
    gate: asyncio.Semaphore
    garment: Garment


class SearchTask(TypedDict):
    gate: asyncio.Semaphore
    key: str
    owners: list[Garment]
    description: Description


class RefineTask(TypedDict):
    gate: asyncio.Semaphore
    garment: Garment
    listings: tuple[Listing, ...]


async def _guarded[T](
    gate: asyncio.Semaphore, owners: Sequence[Garment], work: Awaitable[T]
) -> tuple[T | None, dict[str, str]]:
    async with gate:
        try:
            return await work, {}
        except Exception as error:  # noqa: BLE001
            return None, failure_notes(owners, error)


def build_graph(
    find: FindGarments,
    describe: DescribeGarment,
    search: SearchListings,
    refine: RefineListings,
    budget: SearchBudget,
    versions: Versions,
    max_concurrency: int,
    *,
    max_garments: int,
    describe_people: DescribePeople | None = None,
) -> CompiledStateGraph[MatchState, None, MatchInput, MatchOutput]:
    async def find_node(state: MatchState) -> MatchState:
        photo = state.get("photo")
        if photo is None:
            raise ValueError("the graph needs a photo")
        found = await find(photo)
        garments = gather_garments(found)
        chosen, skipped = pick_for_search(garments, max_garments)
        gate = asyncio.Semaphore(max_concurrency)
        descriptions: dict[str, Description] = {}
        to_describe = list(chosen)
        if describe_people is not None:
            # here, while the photo is held: the state never carries image bytes
            people = await describe_people(photo, found.outfits, chosen, gate)
            descriptions = dict(people.descriptions)
            to_describe = list(people.fallback)
        return {
            "photo": None,
            "gate": gate,
            "found": found,
            "garments": garments,
            "chosen": list(chosen),
            "to_describe": to_describe,
            "descriptions": descriptions,
            "searches": {},
            "ranked": {},
            "notes": skip_notes(skipped, max_garments),
        }

    def fan_out_describe(state: MatchState) -> list[Send] | str:
        return [
            Send("describe", DescribeTask(gate=state["gate"], garment=g))
            for g in state["to_describe"]
        ] or "reserve"

    async def describe_node(task: DescribeTask) -> MatchState:
        garment = task["garment"]
        description, notes = await _guarded(task["gate"], [garment], describe(garment))
        if description is None:
            return {"notes": notes}
        return {"descriptions": {garment.id: description}}

    async def reserve_node(state: MatchState) -> MatchState:
        descriptions = state["descriptions"]
        searched, notes = await budget.reserve(state["chosen"], descriptions)
        return {
            "groups": group_by_search_key(searched, descriptions, search),
            "notes": notes,
        }

    def fan_out_search(state: MatchState) -> list[Send] | str:
        descriptions = state["descriptions"]
        return [
            Send(
                "search",
                SearchTask(
                    gate=state["gate"],
                    key=key,
                    owners=group,
                    description=descriptions[group[0].id],
                ),
            )
            for key, group in state["groups"].items()
        ] or "report"

    async def search_node(task: SearchTask) -> MatchState:
        found, notes = await _guarded(
            task["gate"], task["owners"], search(task["description"])
        )
        if found is None:
            return {"notes": notes}
        return {"searches": {task["key"]: found}}

    async def pair_node(state: MatchState) -> MatchState:
        # the join after the searches: refine fans out once every search is in
        return {}

    def fan_out_refine(state: MatchState) -> list[Send] | str:
        searches = state["searches"]
        return [
            Send(
                "refine",
                RefineTask(
                    gate=state["gate"],
                    garment=garment,
                    listings=searches[key].listings,
                ),
            )
            for key, group in state["groups"].items()
            if key in searches
            for garment in group
        ] or "report"

    async def refine_node(task: RefineTask) -> MatchState:
        garment = task["garment"]
        ranked, notes = await _guarded(
            task["gate"], [garment], refine.ranked(garment, task["listings"])
        )
        if ranked is None:
            return {"notes": notes}
        return {"ranked": {garment.id: ranked}}

    async def report_node(state: MatchState) -> MatchState:
        report = assemble_report(
            state["found"],
            state["garments"],
            state["descriptions"],
            state["ranked"],
            {
                garment.id: key
                for key, group in state["groups"].items()
                if key in state["searches"]
                for garment in group
            },
            refine.top_n,
            state["notes"],
            versions,
        )
        return {"report": report}

    graph = StateGraph(MatchState, input_schema=MatchInput, output_schema=MatchOutput)
    graph.add_node("find", find_node)
    graph.add_node("describe", describe_node)
    graph.add_node("reserve", reserve_node)
    graph.add_node("search", search_node)
    graph.add_node("pair", pair_node)
    graph.add_node("refine", refine_node)
    graph.add_node("report", report_node)
    graph.add_edge(START, "find")
    graph.add_conditional_edges("find", fan_out_describe, ["describe", "reserve"])
    graph.add_edge("describe", "reserve")
    graph.add_conditional_edges("reserve", fan_out_search, ["search", "report"])
    graph.add_edge("search", "pair")
    graph.add_conditional_edges("pair", fan_out_refine, ["refine", "report"])
    graph.add_edge("refine", "report")
    graph.add_edge("report", END)
    return graph.compile()
