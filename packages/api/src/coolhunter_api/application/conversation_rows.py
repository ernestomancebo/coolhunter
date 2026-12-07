"""Turn a MatchReport into the rows the conversation store keeps."""

from coolhunter_api.domain.conversation import StoredGarment, StoredListing
from coolhunter_api.domain.match import GarmentResult, MatchReport


def _rows(
    garment_id: int, label: str, result: GarmentResult
) -> tuple[StoredGarment, tuple[StoredListing, ...]]:
    matches = result.ranked or result.matches
    listings = tuple(
        StoredListing(
            id=f"{garment_id}-{match.rank}",
            title=match.listing.title,
            price=match.listing.price,
            currency=match.listing.currency,
            merchant=match.listing.merchant,
            link=match.listing.link,
            rank=match.rank,
            score=match.score,
        )
        for match in matches
    )
    if matches:
        status = "found"
    elif result.description is None:
        status = "refused"
    else:
        status = "not_found"
    garment = StoredGarment(
        id=garment_id,
        person_label=label,
        class_name=result.garment.class_name,
        description=result.description.text if result.description else None,
        status=status,
        listing_ids=tuple(listing.id for listing in listings),
    )
    return garment, listings


def rows_from_report(
    report: MatchReport,
) -> tuple[tuple[StoredGarment, ...], tuple[StoredListing, ...]]:
    """Garments and every ranked listing; ids run 1.. over people, then the unassigned."""
    garments: list[StoredGarment] = []
    listings: list[StoredListing] = []
    labelled = [
        (f"Person {number}", result)
        for number, person in enumerate(report.people, start=1)
        for result in person.garments
    ] + [("Other", result) for result in report.unassigned]
    for garment_id, (label, result) in enumerate(labelled, start=1):
        garment, rows = _rows(garment_id, label, result)
        garments.append(garment)
        listings.extend(rows)
    return tuple(garments), tuple(listings)
