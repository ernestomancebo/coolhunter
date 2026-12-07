import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application import cache_keys
from coolhunter_api.application.find_garments import FindGarments
from coolhunter_api.application.ports import Finding, FoundGarment
from coolhunter_api.domain.photo import Photo
from coolhunter_api.platform.errors import InvalidPhoto, UpstreamError
from coolhunter_api.testing import (
    FakeClock,
    FakeGarmentFinder,
    InMemoryCropStore,
    fake_finding,
    fake_garment,
    fake_person,
)

PHOTO = Photo(content=b"x", media_type="image/jpeg", width=10, height=10)


def build(finding=None, error=None):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    crops = InMemoryCropStore(clock)
    finder = FakeGarmentFinder(finding, error)
    return FindGarments(finder, crops, 600), crops


def test_crops_are_stored_with_ttl_and_hashed(fake):
    finding = fake_finding(fake)
    use_case, crops = build(finding)
    found = asyncio.run(use_case(PHOTO))
    assert crops.ttls == [600] * 7
    garments = [g for o in found.outfits for g in o.garments] + list(found.unassigned)
    by_id = {g.id: g for g in garments}
    for item in finding.garments:
        stored = by_id[item.garment.id]
        assert stored.crop_hash == cache_keys.crop_hash(item.crop)
        assert stored.crop_ref is not None
        assert asyncio.run(crops.get(stored.crop_ref)) == item.crop


def test_people_keep_order_and_empty_person_is_present(fake):
    finding = fake_finding(fake, people=3, garments_per_person=0, unassigned=0)
    use_case, _ = build(finding)
    found = asyncio.run(use_case(PHOTO))
    assert [o.person.index for o in found.outfits] == [0, 1, 2]
    assert all(o.garments == () for o in found.outfits)


def test_garments_follow_finder_order_per_person(fake):
    finding = fake_finding(fake, people=2, garments_per_person=3, unassigned=0)
    use_case, _ = build(finding)
    found = asyncio.run(use_case(PHOTO))
    assert [g.id for g in found.outfits[0].garments] == ["0", "1", "2"]
    assert [g.id for g in found.outfits[1].garments] == ["3", "4", "5"]


def test_unassigned_garments_are_kept_separate(fake):
    use_case, _ = build(fake_finding(fake, people=1, unassigned=2))
    found = asyncio.run(use_case(PHOTO))
    assert [g.id for g in found.unassigned] == ["3", "4"]
    assert len(found.outfits[0].garments) == 3


def test_garment_assigned_to_a_person_that_does_not_exist_is_unassigned(fake):
    garment = fake_garment(fake, "g1", person=5)
    finding = Finding(
        people=(fake_person(fake, 0, 640, 480),),
        garments=(FoundGarment(garment=garment, crop=b"crop"),),
        notes=(),
    )
    use_case, _ = build(finding)
    found = asyncio.run(use_case(PHOTO))
    assert [g.id for g in found.unassigned] == ["g1"]
    assert found.outfits[0].garments == ()


def test_none_crop_adds_note_and_skips_store(fake):
    garment = fake_garment(fake, "g1", person=0)
    finding = Finding(
        people=(fake_person(fake, 0, 640, 480),),
        garments=(FoundGarment(garment=garment, crop=None),),
        notes=("earlier",),
    )
    use_case, crops = build(finding)
    found = asyncio.run(use_case(PHOTO))
    assert crops.ttls == []
    assert found.notes == ("earlier", "garment g1: crop unusable")
    kept = found.outfits[0].garments[0]
    assert kept.crop_ref is None
    assert kept.crop_hash is None


def test_finder_error_propagates():
    use_case, _ = build(error=InvalidPhoto("bad"))
    with pytest.raises(InvalidPhoto):
        asyncio.run(use_case(PHOTO))


class DownCropStore(InMemoryCropStore):
    async def put(self, crop, ttl_seconds):
        raise UpstreamError("redis is down")


def test_a_failing_crop_store_does_not_fail_the_photo(fake):
    garment = fake_garment(fake, "g1", person=0)
    finding = Finding(
        people=(fake_person(fake, 0, 640, 480),),
        garments=(FoundGarment(garment=garment, crop=b"crop"),),
        notes=("earlier",),
    )
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    use_case = FindGarments(FakeGarmentFinder(finding), DownCropStore(clock), 600)

    found = asyncio.run(use_case(PHOTO))

    assert found.notes == ("earlier", "garment g1: crop unusable")
    kept = found.outfits[0].garments[0]
    assert kept.crop_ref is None
    assert kept.crop_hash is None
