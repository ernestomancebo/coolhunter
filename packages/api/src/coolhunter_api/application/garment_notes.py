"""The per-garment notes of a match, shared by MatchOutfit and the graph adapter."""

import logging
from collections.abc import Sequence

from coolhunter_api.domain.garment import Garment
from coolhunter_api.platform.errors import AppError

logger = logging.getLogger(__name__)


def skip_notes(skipped: Sequence[Garment], max_garments: int) -> dict[str, str]:
    """Notes for the garments pick_for_search left out.

    Crop-less garments get none here: they already carry "crop unusable" from the
    find step.
    """
    notes: dict[str, str] = {}
    for garment in skipped:
        if garment.association.status == "duplicate":
            notes[garment.id] = f"garment {garment.id}: duplicate, not searched"
        elif garment.crop_ref is not None:
            notes[garment.id] = (
                f"garment {garment.id} not searched: at most "
                f"{max_garments} garments are searched per photo"
            )
    return notes


def failure_notes(owners: Sequence[Garment], error: Exception) -> dict[str, str]:
    """One note per garment a failed step was working for.

    One broken garment must not discard the photo. An AppError names its slug;
    anything else is an internal error whose message may carry descriptions or
    URLs, so only its type and the garment id are logged.
    """
    if isinstance(error, AppError):
        return {g.id: f"garment {g.id}: {error.slug}" for g in owners}
    notes: dict[str, str] = {}
    for garment in owners:
        logger.warning("garment %s failed: %s", garment.id, type(error).__name__)
        notes[garment.id] = f"garment {garment.id}: internal-error"
    return notes
