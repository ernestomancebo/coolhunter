import asyncio
import logging
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.cache_keys import crop_hash
from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.find_garments import FindGarments
from coolhunter_api.application.match_outfit import MatchOutfit
from coolhunter_api.application.ports import Described, FoundGarment
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Association
from coolhunter_api.domain.match import Versions
from coolhunter_api.platform.errors import SearchCapExhausted
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_listing,
    fake_photo,
)
from pydantic import BaseModel

VERSIONS = Versions(
    segmenter="seg-1",
    embedders=(("fake", "r0"),),
    vlm_model="fake-vlm",
    search_engine="google_shopping",
)


class Rig:
    def __init__(
        self,
        fake,
        *,
        finding=None,
        describer=None,
        search=None,
        reject_all_thumbnails=False,
        monthly_cap=100,
        max_garments=6,
        max_concurrency=4,
        use_class_hint=False,
        cache=None,
        embedder=None,
    ):
        self.fake = fake
        self.finding = finding or fake_finding(fake, 2, 3, 2)
        self.clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
        self.cache = cache or InMemoryCache(self.clock)
        self.crops = InMemoryCropStore(self.clock)
        self.quota = InMemoryQuotaStore()
        self.texts = {
            crop_hash(f.crop): f"item {f.garment.id}"
            for f in self.finding.garments
            if f.crop is not None
        }
        self.listings = tuple(fake_listing(fake, i) for i in range(1, 4))
        self.describer = describer or FakeDescriber(texts=self.texts)
        self.search = search or FakeShoppingSearch(default=self.listings)
        images = (
            {}
            if reject_all_thumbnails
            else {
                item.thumbnail_url: f"img{item.position}".encode()
                for item in self.listings
            }
        )
        self.search_case = SearchListings(self.search, self.cache, "us", "en", 3600)
        self.build = lambda: MatchOutfit(
            FindGarments(FakeGarmentFinder(self.finding), self.crops, 600),
            DescribeGarment(
                self.describer,
                self.cache,
                self.crops,
                100,
                3600,
                use_class_hint,
                "test-model",
            ),
            self.search_case,
            RefineListings(
                FakeThumbnailFetcher(images),
                [embedder or FakeEmbedder()],
                FakeRefiner(),
                self.cache,
                self.crops,
                3,
                3600,
            ),
            SearchBudget(self.search_case, self.quota, self.clock, monthly_cap),
            max_garments,
            max_concurrency,
            VERSIONS,
        )

    def run(self):
        return asyncio.run(self.build()(fake_photo(self.fake)))


def results(report):
    return [g for p in report.people for g in p.garments] + list(report.unassigned)


def by_id(report):
    return {r.garment.id: r for r in results(report)}


def test_max_garments_caps_describe_and_search(fake):
    rig = Rig(fake, max_garments=6)
    report = rig.run()
    described = [r for r in results(report) if r.description is not None]
    assert len(described) == 6
    assert all(r.matches for r in described)
    assert len(rig.search.calls) == 6
    capped = [n for n in report.notes if "at most 6 garments" in n]
    assert len(capped) == 2
    assert len(report.people) == 2
    assert len(results(report)) == 8


def test_describer_failure_is_one_note(fake):
    finding = fake_finding(fake, 2, 3, 2)
    bad = finding.garments[0]
    rig = Rig(fake, finding=finding, max_garments=8)
    rig.describer = FakeDescriber(texts=rig.texts, fail_for={crop_hash(bad.crop)})
    report = rig.run()
    notes = [n for n in report.notes if n.startswith("garment 0:")]
    assert notes == ["garment 0: describer-failed"]
    result = by_id(report)["0"]
    assert result.description is None and result.matches == ()
    assert all(r.matches for i, r in by_id(report).items() if i != "0")


SECRET = "leaked-internal-detail"


def _assert_no_leak(report, caplog, finding):
    text = " ".join(report.notes) + caplog.text
    assert SECRET not in text
    for record in caplog.records:
        assert SECRET not in record.getMessage()
        assert record.exc_info is None
    assert "item " not in caplog.text
    assert len(report.people) == len(finding.people)


def test_unexpected_describer_error_keeps_the_photo_and_leaks_nothing(fake, caplog):
    finding = fake_finding(fake, 2, 3, 2)
    bad = finding.garments[0]

    class Broken:
        model_id = "broken"

        def __init__(self, texts):
            self.texts = texts

        async def describe(self, crop, max_chars, class_hint):
            if crop == bad.crop:
                raise RuntimeError(SECRET)
            return Described(text=self.texts[crop_hash(crop)], visibility="clear")

    rig = Rig(fake, finding=finding, max_garments=8)
    rig.describer = Broken(rig.texts)
    with caplog.at_level(logging.DEBUG):
        report = rig.run()
    assert [n for n in report.notes if n.startswith("garment 0:")] == [
        "garment 0: internal-error"
    ]
    assert len(results(report)) == 8
    assert by_id(report)["0"].description is None
    assert all(r.matches for i, r in by_id(report).items() if i != "0")
    assert "RuntimeError" in caplog.text and "0" in caplog.text
    _assert_no_leak(report, caplog, finding)


def test_unexpected_embedder_error_keeps_the_photo_and_leaks_nothing(fake, caplog):
    finding = fake_finding(fake, 2, 3, 2)
    bad = finding.garments[3]

    class Broken(FakeEmbedder):
        async def embed(self, images):
            if bad.crop in images:
                raise RuntimeError(SECRET)
            return await super().embed(images)

    rig = Rig(fake, finding=finding, max_garments=8, embedder=Broken())
    with caplog.at_level(logging.DEBUG):
        report = rig.run()
    assert [n for n in report.notes if n.startswith("garment 3:")] == [
        "garment 3: internal-error"
    ]
    assert len(results(report)) == 8
    assert by_id(report)["3"].matches == ()
    assert by_id(report)["3"].description is not None
    assert all(r.matches for i, r in by_id(report).items() if i != "3")
    _assert_no_leak(report, caplog, finding)


def test_thumbnail_failure_gives_no_matches_and_no_note(fake):
    rig = Rig(fake, reject_all_thumbnails=True)
    report = rig.run()
    assert all("at most" in n for n in report.notes)
    assert all(r.matches == () for r in results(report))


def test_quota_searches_best_misses_and_notes_the_rest(fake):
    rig = Rig(fake, max_garments=4, monthly_cap=2)
    report = rig.run()
    best = sorted(
        (f.garment for f in rig.finding.garments), key=lambda g: (-g.score, g.id)
    )[:4]
    searched = {r.garment.id for r in results(report) if r.matches}
    assert searched == {best[0].id, best[1].id}
    for g in best[2:]:
        assert (
            f"garment {g.id} not searched: monthly search cap reached" in report.notes
        )
    assert len(rig.search.calls) == 2
    assert len(report.people) == 2
    assert rig.quota.calls == [("2026-03", 4, 2)]


def test_cache_hits_are_searched_and_reserve_only_the_misses(fake):
    rig = Rig(fake, max_garments=4, monthly_cap=100)
    rig.run()
    assert rig.quota.calls == [("2026-03", 4, 100)]
    report = rig.run()
    assert rig.quota.calls == [("2026-03", 4, 100)]
    assert len(rig.search.calls) == 4
    assert sum(1 for r in results(report) if r.matches) == 4


def test_all_cached_reserves_nothing_even_with_a_zero_cap(fake):
    first = Rig(fake, max_garments=4, monthly_cap=100)
    first.run()
    second = Rig(
        fake, finding=first.finding, max_garments=4, monthly_cap=0, cache=first.cache
    )
    report = second.run()
    assert sum(1 for r in results(report) if r.matches) == 4
    assert second.quota.calls == []


def test_zero_cap_with_a_miss_raises_and_searches_nothing(fake):
    rig = Rig(fake, monthly_cap=0)
    with pytest.raises(SearchCapExhausted):
        rig.run()
    assert rig.search.calls == []


def test_quota_rolls_over_with_the_utc_month(fake):
    rig = Rig(fake, max_garments=2, monthly_cap=2)
    rig.run()
    rig.clock.advance(20 * 86400)
    rig.run()
    assert [c[0] for c in rig.quota.calls] == ["2026-03", "2026-04"]
    assert rig.quota.used == {"2026-03": 2, "2026-04": 2}


def test_failed_search_keeps_its_reservation(fake):
    finding = fake_finding(fake, 2, 3, 2)
    rig = Rig(fake, finding=finding, max_garments=3, monthly_cap=10)
    rig.search = FakeShoppingSearch(
        default=rig.listings, fail_for={"item 0", "item 1", "item 2", "item 3"}
    )
    rig.search_case = SearchListings(rig.search, rig.cache, "us", "en", 3600)
    report = rig.run()
    assert rig.quota.used == {"2026-03": 3}
    assert any(n.endswith(": search-failed") for n in report.notes)


def test_crop_less_garments_get_no_cap_or_quota_note(fake):
    finding = fake_finding(fake, 1, 2, 0)
    bare = fake_finding(fake, 1, 1, 0).garments[0]
    bare = FoundGarment(
        garment=bare.garment.model_copy(update={"id": "bare", "score": 0.99}),
        crop=None,
    )
    finding = finding.model_copy(update={"garments": (*finding.garments, bare)})
    rig = Rig(fake, finding=finding, max_garments=1, monthly_cap=0)
    with pytest.raises(SearchCapExhausted):
        rig.run()
    rig = Rig(fake, finding=finding, max_garments=1, monthly_cap=100)
    report = rig.run()
    assert "garment bare: crop unusable" in report.notes
    assert [n for n in report.notes if "garment bare" in n] == [
        "garment bare: crop unusable"
    ]
    capped = [n for n in report.notes if "at most 1 garments" in n]
    assert len(capped) == 1 and "bare" not in capped[0]
    quota_rig = Rig(fake, finding=finding, max_garments=2, monthly_cap=1)
    report = quota_rig.run()
    quota_notes = [n for n in report.notes if "monthly search cap" in n]
    assert len(quota_notes) == 1 and "bare" not in quota_notes[0]
    assert [n for n in report.notes if "garment bare" in n] == [
        "garment bare: crop unusable"
    ]


def test_class_hint_reaches_the_describer(fake):
    rig = Rig(fake, use_class_hint=True, max_garments=8)
    rig.run()
    classes = {f.garment.class_name for f in rig.finding.garments}
    hints = {hint for _, hint in rig.describer.calls}
    assert hints == classes


def test_concurrency_never_exceeds_the_limit(fake):
    class Probe:
        model_id = "probe"

        def __init__(self):
            self.live = 0
            self.peak = 0

        async def describe(self, crop, max_chars, class_hint):
            self.live += 1
            self.peak = max(self.peak, self.live)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.live -= 1
            return Described(text=f"probe {crop_hash(crop)[:8]}", visibility="clear")

    probe = Probe()
    rig = Rig(fake, describer=probe, max_garments=8, max_concurrency=2)
    rig.run()
    assert probe.peak == 2


def test_result_order_follows_the_finding(fake):
    class Slow:
        model_id = "slow"

        async def describe(self, crop, max_chars, class_hint):
            await asyncio.sleep(0.02 / (1 + crop[0]))
            return Described(text=f"slow {crop_hash(crop)[:8]}", visibility="clear")

    finding = fake_finding(fake, 2, 3, 2)
    rig = Rig(fake, finding=finding, describer=Slow(), max_garments=8)
    report = rig.run()
    assert [g.garment.id for g in report.people[0].garments] == ["0", "1", "2"]
    assert [g.garment.id for g in report.people[1].garments] == ["3", "4", "5"]
    assert [g.garment.id for g in report.unassigned] == ["6", "7"]


def test_person_without_garments_is_in_people(fake):
    finding = fake_finding(fake, 2, 0, 1)
    report = Rig(fake, finding=finding).run()
    assert len(report.people) == 2
    assert all(p.garments == () for p in report.people)


def _contains_bytes(value):
    if isinstance(value, bytes | bytearray):
        return True
    if isinstance(value, BaseModel):
        return any(_contains_bytes(getattr(value, n)) for n in type(value).model_fields)
    if isinstance(value, dict):
        return any(_contains_bytes(v) for v in value.values())
    if isinstance(value, tuple | list):
        return any(_contains_bytes(v) for v in value)
    return False


def test_report_holds_no_bytes(fake):
    report = Rig(fake).run()
    assert not _contains_bytes(report)
    assert not _contains_bytes(report.model_dump())
    assert "b'" not in repr(report) and 'b"' not in repr(report)


def _duplicate(fake, finding, id_="dup", score=0.99):
    donor = finding.garments[0]
    garment = donor.garment.model_copy(
        update={
            "id": id_,
            "score": score,
            "association": Association(
                status="duplicate", person=0, share=0.9, reason="already worn"
            ),
        }
    )
    return FoundGarment(garment=garment, crop=fake.binary(64))


def test_duplicate_takes_no_slot_is_not_described_or_searched(fake):
    finding = fake_finding(fake, 1, 3, 0)
    dup = _duplicate(fake, finding)
    finding = finding.model_copy(update={"garments": (*finding.garments, dup)})
    rig = Rig(fake, finding=finding, max_garments=2, monthly_cap=100)
    report = rig.run()
    described = {h for h, _ in rig.describer.calls}
    assert crop_hash(dup.crop) not in described
    assert len(rig.search.calls) == 2
    assert by_id(report)["dup"].description is None
    assert by_id(report)["dup"].matches == ()
    assert [n for n in report.notes if "garment dup" in n] == [
        "garment dup: duplicate, not searched"
    ]
    capped = [n for n in report.notes if "at most 2 garments" in n]
    assert len(capped) == 1 and "dup" not in capped[0]
    assert rig.quota.calls == [("2026-03", 2, 100)]


def test_duplicate_gets_no_quota_note_either(fake):
    finding = fake_finding(fake, 1, 2, 0)
    dup = _duplicate(fake, finding)
    finding = finding.model_copy(update={"garments": (*finding.garments, dup)})
    report = Rig(fake, finding=finding, max_garments=3, monthly_cap=1).run()
    assert [n for n in report.notes if "garment dup" in n] == [
        "garment dup: duplicate, not searched"
    ]
    assert len([n for n in report.notes if "monthly search cap" in n]) == 1


def _scored(finding, scores):
    garments = tuple(
        FoundGarment(garment=f.garment.model_copy(update={"score": s}), crop=f.crop)
        for f, s in zip(finding.garments, scores, strict=True)
    )
    return finding.model_copy(update={"garments": garments})


def test_same_description_reserves_and_searches_once(fake):
    finding = fake_finding(fake, 1, 2, 0)
    rig = Rig(fake, finding=finding, monthly_cap=100)
    rig.describer = FakeDescriber(default="blue denim jacket")
    report = rig.run()
    assert rig.quota.calls == [("2026-03", 1, 100)]
    assert len(rig.search.calls) == 1
    assert all(r.matches for r in results(report))
    assert len(results(report)) == 2
    assert not [n for n in report.notes if "not searched" in n]


def test_a_single_search_still_fits_a_grant_of_one(fake):
    finding = fake_finding(fake, 1, 2, 0)
    rig = Rig(fake, finding=finding, monthly_cap=1)
    rig.describer = FakeDescriber(default="blue denim jacket")
    report = rig.run()
    assert all(r.matches for r in results(report))
    assert rig.quota.used == {"2026-03": 1}


def test_mixed_hits_duplicate_keys_and_misses_under_a_small_cap(fake):
    finding = _scored(fake_finding(fake, 1, 7, 0), [0.9, 0.4, 0.8, 0.7, 0.6, 0.5, 0.45])
    text_by_id = {
        "0": "alpha",
        "1": "alpha",
        "2": "beta",
        "3": "beta",
        "4": "gamma",
        "5": "delta",
        "6": "delta",
    }
    rig = Rig(fake, finding=finding, max_garments=7, monthly_cap=2)
    rig.describer = FakeDescriber(
        texts={crop_hash(f.crop): text_by_id[f.garment.id] for f in finding.garments}
    )
    asyncio.run(rig.search_case(Description(text="alpha")))
    seeded = len(rig.search.calls)
    report = rig.run()
    assert rig.quota.calls == [("2026-03", 3, 2)]
    assert [c[0] for c in rig.search.calls[seeded:]] == ["beta", "gamma"]
    found = by_id(report)
    for served in ("0", "1", "2", "3", "4"):
        assert found[served].matches, served
    for left in ("5", "6"):
        assert found[left].matches == ()
        assert found[left].description is not None
        assert (
            f"garment {left} not searched: monthly search cap reached" in report.notes
        )
    assert len([n for n in report.notes if "monthly search cap" in n]) == 2


def test_hits_are_served_with_a_zero_cap_next_to_distinct_misses(fake):
    finding = fake_finding(fake, 1, 2, 0)
    rig = Rig(fake, finding=finding, monthly_cap=0)
    rig.describer = FakeDescriber(
        texts={
            crop_hash(finding.garments[0].crop): "alpha",
            crop_hash(finding.garments[1].crop): "beta",
        }
    )
    asyncio.run(rig.search_case(Description(text="alpha")))
    with pytest.raises(SearchCapExhausted):
        rig.run()


def test_report_carries_versions(fake):
    assert Rig(fake).run().versions == VERSIONS


def test_fragmentary_garment_gets_a_note_and_no_search(fake):
    finding = fake_finding(fake, 1, 1, 0)
    only = finding.garments[0]
    rig = Rig(fake, finding=finding)
    rig.describer = FakeDescriber(
        texts=rig.texts,
        visibility={crop_hash(only.crop): "partial"},
    )
    report = rig.run()
    assert report.notes == ("garment 0: crop-fragmentary",)
    assert by_id(report)["0"].description is None
    assert rig.search.calls == []
    assert rig.quota.calls == []
