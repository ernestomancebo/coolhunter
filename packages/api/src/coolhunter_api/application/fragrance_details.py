"""What the results panel shows beyond a card: notes, a few facts and the 10ML link.

Nothing here keeps or logs anything. The provider's own sentences (`character`,
differences, closeness) never leave this module; provider text is clipped as the
model lines are.
"""

import asyncio
from collections.abc import Sequence
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import (
    FragranceDiscovery as FragranceDiscoveryPort,
)
from coolhunter_api.domain.fragrance import FragranceProfile, FragranceRef
from coolhunter_api.domain.fragrance_taste import projection_label
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)

MOST_IDS = 6
_AT_ONCE = 3
_MOST_NOTES = 5
# the clip the model lines use for provider text
_PROVIDER_TEXT = 80


class FragranceDetails(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    notes: tuple[str, ...]
    accords: tuple[str, ...]
    projection_label: str | None
    year: int | None
    audience: str | None
    url: str | None


def _clip(text: str) -> str:
    return text[:_PROVIDER_TEXT]


def _notes(profile: FragranceProfile) -> tuple[str, ...]:
    if profile.key_notes:
        raw = profile.key_notes
    elif profile.pyramid is not None:
        pyramid = profile.pyramid
        raw = (*(pyramid.top or ()), *(pyramid.heart or ()), *(pyramid.base or ()))
    else:
        raw = ()
    seen: dict[str, str] = {}
    for note in raw:
        text = _clip(note.strip())
        if text:
            seen.setdefault(text.casefold(), text)
    return tuple(seen.values())[:_MOST_NOTES]


def _tenml_url(url: str | None) -> str | None:
    if url is None:
        return None
    try:
        parsed = urlsplit(url)
        ok = (
            parsed.scheme == "https"
            and parsed.hostname == "10ml.com"
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
        )
    except ValueError:
        return None
    return url if ok else None


def _details(profile: FragranceProfile) -> FragranceDetails:
    return FragranceDetails(
        id=profile.id,
        notes=_notes(profile),
        accords=tuple(_clip(a) for a in (profile.accords or ()))[:_MOST_NOTES],
        projection_label=projection_label(profile.projection),
        year=profile.year,
        audience=profile.audience,
        url=_tenml_url(profile.source_url),
    )


class FragranceDetailService:
    def __init__(self, discovery: FragranceDiscoveryPort) -> None:
        self._discovery = discovery

    async def details(self, ids: Sequence[str]) -> tuple[FragranceDetails, ...]:
        """Details for provider ids, in order; a failed or unknown id is left out."""
        if len(ids) > MOST_IDS:
            raise ValueError("too many fragrance ids")
        slots = asyncio.Semaphore(_AT_ONCE)

        async def one(provider_id: str) -> FragranceDetails | None:
            async with slots:
                try:
                    lookup = await self._discovery.get(
                        FragranceRef(provider_id=provider_id)
                    )
                except (
                    FragranceCatalogUnavailable,
                    FragranceNotInIndex,
                    FragranceQueryRejected,
                ):
                    return None
            # another version is never passed off as the one asked for
            if lookup.profile is None or lookup.status not in (
                "found",
                "assumed_concentration",
            ):
                return None
            return _details(lookup.profile)

        found = await asyncio.gather(*(one(i) for i in ids))
        return tuple(d for d in found if d is not None)
