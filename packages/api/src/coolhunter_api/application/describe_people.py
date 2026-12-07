"""Describe each person once from their person crop, and tie the listed garments to ours.

A person crop shows the real background and the face, so it may only go to a describer
on this machine (ADR 0006); the entrypoint refuses to start otherwise.
"""

import asyncio
import logging
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from coolhunter_api.application.cache_keys import (
    PERSON_PROMPT_VERSION,
    crop_hash,
    person_garments_key,
)
from coolhunter_api.application.ports import Cache, PersonCropper, PersonDescriber
from coolhunter_api.domain.description import Description, shorten
from coolhunter_api.domain.garment import Garment, Outfit, PersonGarment
from coolhunter_api.domain.photo import Person, Photo

logger = logging.getLogger(__name__)

# A sweater or cardigan is a top to one model and an outer layer to another.
INTERCHANGEABLE: dict[str, tuple[str, ...]] = {"top": ("outer",), "outer": ("top",)}
_ACCEPTED = ("clear", "partial")
_LISTED = TypeAdapter(tuple[PersonGarment, ...])


class PeopleDescribed(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    descriptions: dict[str, Description]
    # the chosen garments the person path did not describe, in chosen order
    fallback: tuple[Garment, ...]


def attach(
    garments: Sequence[Garment],
    listed: Sequence[PersonGarment],
    max_chars: int,
) -> dict[str, Description]:
    """Descriptions for one person's garments from the garments the describer listed.

    Best score first, each garment takes the first unused listed item of its own class;
    a second pass lets the rest take an interchangeable class. A listed item no garment
    takes is dropped (it has no segmenter garment, so the model may have invented it).
    An unclear item, or one that shortens to nothing, describes nothing.
    """
    ordered = sorted(garments, key=lambda g: (-g.score, g.id))
    free = list(range(len(listed)))
    taken: dict[str, PersonGarment] = {}
    for classes in (lambda c: (c,), lambda c: INTERCHANGEABLE.get(c, ())):
        for garment in ordered:
            if garment.id in taken:
                continue
            wanted = classes(garment.class_name)
            index = next((i for i in free if listed[i].class_name in wanted), None)
            if index is not None:
                free.remove(index)
                taken[garment.id] = listed[index]
    descriptions: dict[str, Description] = {}
    for garment_id, item in taken.items():
        if item.visibility not in _ACCEPTED:
            continue
        text = shorten(item.text, max_chars)
        if text:
            descriptions[garment_id] = Description(text=text)
    return descriptions


class DescribePeople:
    def __init__(
        self,
        describer: PersonDescriber,
        cropper: PersonCropper,
        cache: Cache,
        max_chars: int,
        ttl_seconds: int,
        model_id: str,
        prompt_version: str = PERSON_PROMPT_VERSION,
    ) -> None:
        self._describer = describer
        self._cropper = cropper
        self._cache = cache
        self._max_chars = max_chars
        self._ttl_seconds = ttl_seconds
        self._model_id = model_id
        self._prompt_version = prompt_version

    async def __call__(
        self,
        photo: Photo,
        outfits: Sequence[Outfit],
        chosen: Sequence[Garment],
        gate: asyncio.Semaphore,
    ) -> PeopleDescribed:
        chosen_ids = {g.id for g in chosen}
        work = [
            (outfit.person, [g for g in outfit.garments if g.id in chosen_ids])
            for outfit in outfits
        ]
        work = [(person, garments) for person, garments in work if garments]
        found = await asyncio.gather(
            *(self._person(photo, person, garments, gate) for person, garments in work)
        )
        descriptions: dict[str, Description] = {}
        for part in found:
            descriptions.update(part)
        fallback = tuple(g for g in chosen if g.id not in descriptions)
        return PeopleDescribed(descriptions=descriptions, fallback=fallback)

    async def _person(
        self,
        photo: Photo,
        person: Person,
        garments: Sequence[Garment],
        gate: asyncio.Semaphore,
    ) -> dict[str, Description]:
        async with gate:
            try:
                listed = await self._listed(photo, person)
            except Exception as error:  # noqa: BLE001 - the garments fall back instead
                # the message may carry a URL or model output: log the type only
                logger.warning(
                    "person %s not described: %s", person.index, type(error).__name__
                )
                return {}
        return attach(garments, listed, self._max_chars)

    async def _listed(self, photo: Photo, person: Person) -> tuple[PersonGarment, ...]:
        crop = await self._cropper.crop(photo, person.box)
        key = person_garments_key(crop_hash(crop), self._model_id, self._prompt_version)
        cached = await self._cache.get(key)
        if cached is not None:
            try:
                return _LISTED.validate_json(cached)
            except ValidationError:
                pass  # an entry we cannot read is a miss
        # The raw texts are cached; attach shortens them, so max_chars is not in the key.
        listed = tuple(await self._describer.describe(crop, self._max_chars))
        await self._cache.set(
            key, _LISTED.dump_json(listed).decode(), self._ttl_seconds
        )
        return listed
