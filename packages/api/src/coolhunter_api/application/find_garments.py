from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.cache_keys import crop_hash
from coolhunter_api.application.ports import CropStore, GarmentFinder
from coolhunter_api.domain.garment import Garment, Outfit
from coolhunter_api.domain.photo import Photo
from coolhunter_api.platform.errors import UpstreamError


class Found(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    outfits: tuple[Outfit, ...]
    unassigned: tuple[Garment, ...]
    notes: tuple[str, ...]


class FindGarments:
    def __init__(
        self, finder: GarmentFinder, crops: CropStore, crop_ttl_seconds: int
    ) -> None:
        self._finder = finder
        self._crops = crops
        self._crop_ttl_seconds = crop_ttl_seconds

    async def __call__(self, photo: Photo) -> Found:
        finding = await self._finder.find(photo)
        notes = list(finding.notes)
        by_person: dict[int, list[Garment]] = {p.index: [] for p in finding.people}
        unassigned: list[Garment] = []
        for found in finding.garments:
            garment = found.garment
            ref = None
            if found.crop is not None:
                try:
                    ref = await self._crops.put(found.crop, self._crop_ttl_seconds)
                except UpstreamError:
                    pass  # the store is down: the garment has no usable crop
            if found.crop is None or ref is None:
                notes.append(f"garment {garment.id}: crop unusable")
            else:
                garment = garment.model_copy(
                    update={"crop_ref": ref, "crop_hash": crop_hash(found.crop)}
                )
            person = garment.association.person
            if garment.association.status == "assigned" and person in by_person:
                by_person[person].append(garment)
            else:
                unassigned.append(garment)
        outfits = tuple(
            Outfit(person=p, garments=tuple(by_person[p.index])) for p in finding.people
        )
        return Found(outfits=outfits, unassigned=tuple(unassigned), notes=tuple(notes))
