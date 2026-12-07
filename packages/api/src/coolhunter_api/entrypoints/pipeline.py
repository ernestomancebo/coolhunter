"""Run the match graph on one photo: shared by POST /v1/match and the Keiki processor."""

from typing import Any

from coolhunter_api.domain.match import MatchReport
from coolhunter_api.domain.photo import Photo
from coolhunter_api.entrypoints.schemas import MatchResponse


async def analyse_photo(graph: Any, photo: Photo) -> MatchReport:
    """The domain report, with every ranked listing per garment."""
    result = await graph.ainvoke({"photo": photo})
    return result["report"]


async def match_photo(graph: Any, photo: Photo) -> MatchResponse:
    return MatchResponse.from_report(await analyse_photo(graph, photo))
