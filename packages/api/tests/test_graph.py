import asyncio
from datetime import UTC, datetime

import pytest
import structlog.testing
from coolhunter_api.application.cache_keys import crop_hash
from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.describe_people import DescribePeople
from coolhunter_api.application.find_garments import FindGarments
from coolhunter_api.application.match_outfit import MatchOutfit
from coolhunter_api.application.ports import Described, Finding, FoundGarment
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.garment import Association, PersonGarment
from coolhunter_api.domain.match import Versions
from coolhunter_api.entrypoints.graph import build_graph
from coolhunter_api.entrypoints.pipeline import analyse_photo, match_photo
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.platform.errors import SearchCapExhausted
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakePersonCropper,
    FakePersonDescriber,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_garment,
    fake_listing,
    fake_person,
    fake_photo,
)
from pydantic import BaseModel

VERSIONS = Versions(
    segmenter="seg-1",
    embedders=(("fake", "r0"),),
    vlm_model="fake-vlm",
    search_engine="google_shopping",
)


def _texts(finding):
    return {
        crop_hash(f.crop): f"item {f.garment.id}"
        for f in finding.garments
        if f.crop is not None
    }


class World:
    """One set of use cases over fresh stores; build two to compare the paths."""

    def __init__(
        self,
        finding,
        listings,
        *,
        describer=None,
        search_fail_for=None,
        monthly_cap=100,
        max_garments=6,
        max_concurrency=4,
        finder=None,
        person_describer=None,
        top_n=3,
    ):
        clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
        cache = InMemoryCache(clock)
        crops = InMemoryCropStore(clock)
        self.quota = InMemoryQuotaStore()
        self.describer = (describer or (lambda t: FakeDescriber(texts=t)))(
            _texts(finding)
        )
        self.search = FakeShoppingSearch(default=listings, fail_for=search_fail_for)
        search_case = SearchListings(self.search, cache, "us", "en", 3600)
        images = {
            item.thumbnail_url: f"img{item.position}".encode() for item in listings
        }
        self.find = FindGarments(finder or FakeGarmentFinder(finding), crops, 600)
        self.describe = DescribeGarment(
            self.describer, cache, crops, 100, 3600, False, "test-model"
        )
        self.search_case = search_case
        self.refine = RefineListings(
            FakeThumbnailFetcher(images),
            [FakeEmbedder()],
            FakeRefiner(),
            cache,
            crops,
            top_n,
            3600,
        )
        self.budget = SearchBudget(search_case, self.quota, clock, monthly_cap)
        self.person_describer = person_describer
        self.describe_people = (
            None
            if person_describer is None
            else DescribePeople(
                person_describer, FakePersonCropper(), cache, 100, 3600, "test-model"
            )
        )
        self.max_garments = max_garments
        self.max_concurrency = max_concurrency

    def match_outfit(self):
        return MatchOutfit(
            self.find,
            self.describe,
            self.search_case,
            self.refine,
            self.budget,
            self.max_garments,
            self.max_concurrency,
            VERSIONS,
            describe_people=self.describe_people,
        )

    def graph(self):
        return build_graph(
            self.find,
            self.describe,
            self.search_case,
            self.refine,
            self.budget,
            VERSIONS,
            self.max_concurrency,
            max_garments=self.max_garments,
            describe_people=self.describe_people,
        )


async def _run_graph(world, photo):
    result = await world.graph().ainvoke({"photo": photo})
    return result["report"]


def _duplicate(fake, finding):
    donor = finding.garments[0]
    garment = donor.garment.model_copy(
        update={
            "id": "dup",
            "score": 0.99,
            "association": Association(
                status="duplicate", person=0, share=0.9, reason="already worn"
            ),
        }
    )
    return FoundGarment(garment=garment, crop=fake.binary(64))


def _normal(fake):
    return fake_finding(fake, 2, 3, 2), {"max_garments": 6}


def _fragmentary(fake):
    finding = fake_finding(fake, 2, 2, 1)
    only = crop_hash(finding.garments[0].crop)

    def describer(texts):
        return FakeDescriber(texts=texts, visibility={only: "partial"})

    return finding, {"describer": describer, "max_garments": 8}


def _duplicate_garment(fake):
    finding = fake_finding(fake, 1, 3, 0)
    finding = finding.model_copy(
        update={"garments": (*finding.garments, _duplicate(fake, finding))}
    )
    return finding, {"max_garments": 2}


def _partial_quota(fake):
    return fake_finding(fake, 2, 3, 2), {"max_garments": 4, "monthly_cap": 2}


def _describer_failure(fake):
    finding = fake_finding(fake, 2, 3, 2)
    bad = crop_hash(finding.garments[0].crop)

    def describer(texts):
        return FakeDescriber(texts=texts, fail_for={bad})

    return finding, {"describer": describer, "max_garments": 8}


def _unexpected_describer_error(fake):
    finding = fake_finding(fake, 2, 3, 2)
    bad = finding.garments[1].crop

    class Broken:
        model_id = "broken"

        def __init__(self, texts):
            self.texts = texts
            self.calls = []

        async def describe(self, crop, max_chars, class_hint):
            self.calls.append((crop_hash(crop), class_hint))
            if crop == bad:
                raise RuntimeError("boom")
            return Described(text=self.texts[crop_hash(crop)], visibility="clear")

    return finding, {"describer": Broken, "max_garments": 8}


def _zero_garments(fake):
    return fake_finding(fake, 2, 0, 0), {}


def _shared_description(fake):
    def describer(texts):
        return FakeDescriber(default="blue denim jacket")

    return fake_finding(fake, 1, 3, 0), {"describer": describer}


def _crop_less(fake):
    finding = fake_finding(fake, 1, 2, 0)
    bare = FoundGarment(
        garment=finding.garments[0].garment.model_copy(
            update={"id": "bare", "score": 0.99}
        ),
        crop=None,
    )
    finding = finding.model_copy(update={"garments": (*finding.garments, bare)})
    return finding, {"max_garments": 1}


def _search_failure(fake):
    return fake_finding(fake, 2, 2, 0), {
        "max_garments": 4,
        "search_fail_for": {"item 0", "item 2"},
    }


SCENARIOS = {
    "normal": _normal,
    "fragmentary": _fragmentary,
    "duplicate": _duplicate_garment,
    "partial-quota": _partial_quota,
    "describer-failure": _describer_failure,
    "unexpected-describer-error": _unexpected_describer_error,
    "zero-garments": _zero_garments,
    "shared-description": _shared_description,
    "crop-less": _crop_less,
    "search-failure": _search_failure,
}


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_graph_report_equals_match_outfit_report(fake, scenario):
    finding, options = SCENARIOS[scenario](fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    reference = World(finding, listings, **options)
    graphed = World(finding, listings, **options)

    expected = asyncio.run(reference.match_outfit()(photo))
    actual = asyncio.run(_run_graph(graphed, photo))

    assert actual == expected
    assert sorted(graphed.search.calls) == sorted(reference.search.calls)
    assert graphed.quota.calls == reference.quota.calls
    assert sorted(graphed.describer.calls) == sorted(reference.describer.calls)


def test_scenarios_exercise_notes(fake):
    # the parity test only means something if the scenarios produce notes
    finding, options = _describer_failure(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    report = asyncio.run(
        _run_graph(World(finding, listings, **options), fake_photo(fake))
    )
    assert "garment 0: describer-failed" in report.notes


def test_unexpected_error_logs_type_and_id_only(fake):
    finding, options = _unexpected_describer_error(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    with structlog.testing.capture_logs() as logs:
        report = asyncio.run(
            _run_graph(World(finding, listings, **options), fake_photo(fake))
        )
    assert "garment 1: internal-error" in report.notes
    assert [log["event"] for log in logs] == ["garment_failed"]
    assert logs[0]["error_type"] == "RuntimeError"
    assert "boom" not in repr(logs)


def test_zero_quota_raises_search_cap_exhausted(fake):
    finding = fake_finding(fake, 2, 3, 2)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    world = World(finding, listings, monthly_cap=0)
    with pytest.raises(SearchCapExhausted):
        asyncio.run(_run_graph(world, fake_photo(fake)))
    assert world.search.calls == []


def _holds(value, needle, seen=None):
    seen = seen if seen is not None else set()
    if id(value) in seen:
        return False
    seen.add(id(value))
    if isinstance(value, bytes | bytearray | memoryview):
        return needle in bytes(value)
    if isinstance(value, str):
        return False
    if isinstance(value, BaseModel):
        return any(
            _holds(getattr(value, n), needle, seen) for n in type(value).model_fields
        )
    if isinstance(value, dict):
        return any(
            _holds(k, needle, seen) or _holds(v, needle, seen) for k, v in value.items()
        )
    if isinstance(value, list | tuple | set | frozenset):
        return any(_holds(v, needle, seen) for v in value)
    if hasattr(value, "__dict__"):
        return _holds(vars(value), needle, seen)
    return False


def test_state_never_contains_image_bytes(fake):
    finding = fake_finding(fake, 2, 3, 2)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    graph = World(finding, listings, max_garments=8).graph()

    async def collect():
        values = [
            c async for c in graph.astream({"photo": photo}, stream_mode="values")
        ]
        updates = [
            c async for c in graph.astream({"photo": photo}, stream_mode="updates")
        ]
        final = await graph.ainvoke({"photo": photo})
        return values, updates, final

    values, updates, final = asyncio.run(collect())
    # the first values chunk is the input itself; everything after find is clean
    assert _holds(values[0], photo.content)
    assert len(values) > 2
    for chunk in values[1:]:
        assert chunk.get("photo") is None
        assert not _holds(chunk, photo.content)
    assert updates[0] == {"find": updates[0]["find"]}
    assert updates[0]["find"]["photo"] is None
    for chunk in updates:
        assert not _holds(chunk, photo.content)
    assert not _holds(final, photo.content)
    assert "report" in final


class _SequenceFinder:
    version = "sequence"

    def __init__(self, findings):
        self._findings = list(findings)

    async def find(self, photo):
        return self._findings.pop(0)


def test_no_checkpointer_nothing_persisted(fake):
    first = fake_finding(fake, 2, 3, 2)
    second = Finding(people=first.people[:1], garments=(), notes=())
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    world = World(
        first,
        listings,
        max_garments=8,
        describer=lambda t: FakeDescriber(
            texts=t, fail_for={crop_hash(first.garments[0].crop)}
        ),
        finder=_SequenceFinder([first, second]),
    )
    graph = world.graph()
    assert graph.checkpointer is None

    async def twice():
        one = await graph.ainvoke({"photo": fake_photo(fake)})
        two = await graph.ainvoke({"photo": fake_photo(fake)})
        return one, two

    one, two = asyncio.run(twice())
    assert one["report"].notes and len(one["report"].people) == 2
    report = two["report"]
    assert report.notes == ()
    assert report.unassigned == ()
    assert len(report.people) == 1
    assert report.people[0].garments == ()
    assert set(two) == {"report"}


def test_concurrency_is_capped(fake):
    class Probe:
        model_id = "probe"

        def __init__(self, texts):
            self.live = 0
            self.peak = 0
            self.calls = []

        async def describe(self, crop, max_chars, class_hint):
            self.live += 1
            self.peak = max(self.peak, self.live)
            for _ in range(3):
                await asyncio.sleep(0)
            self.live -= 1
            return Described(text=f"probe {crop_hash(crop)[:8]}", visibility="clear")

    finding = fake_finding(fake, 2, 3, 2)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    world = World(finding, listings, describer=Probe, max_garments=8, max_concurrency=2)
    asyncio.run(_run_graph(world, fake_photo(fake)))
    assert world.describer.peak == 2


def test_concurrency_gate_is_per_run(fake):
    # two runs of one compiled graph on two event loops: a semaphore bound at
    # build time to the first loop would break the second
    finding = fake_finding(fake, 1, 2, 0)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    graph = World(finding, listings, max_concurrency=1).graph()
    for _ in range(2):
        result = asyncio.run(graph.ainvoke({"photo": fake_photo(fake)}))
        assert "report" in result


# the person path (person_describer_enabled)


def _classed_finding(fake):
    people = (fake_person(fake, 0, 640, 480), fake_person(fake, 1, 640, 480))
    specs = [
        ("top0", "top", 0.9, 0),
        ("pants0", "pants", 0.8, 0),
        ("shoes0", "footwear", 0.7, 0),
        ("outer1", "outer", 0.85, 1),
        ("bag1", "bag", 0.6, 1),
        ("other", "top", 0.5, None),
    ]
    garments = tuple(
        FoundGarment(
            garment=fake_garment(fake, id, person=who, score=score, class_name=cls),
            crop=fake.binary(64),
        )
        for id, cls, score, who in specs
    )
    return Finding(people=people, garments=garments, notes=())


def _person_describer(finding, photo, fail_second=False):
    p0, p1 = finding.people
    key0 = crop_hash(FakePersonCropper.bytes_for(photo, p0.box))
    key1 = crop_hash(FakePersonCropper.bytes_for(photo, p1.box))
    return FakePersonDescriber(
        garments={
            key0: [
                PersonGarment(class_name="top", text="tee, white", visibility="clear"),
                PersonGarment(
                    class_name="pants", text="jeans, blue", visibility="partial"
                ),
                PersonGarment(class_name="headwear", text="cap", visibility="clear"),
                PersonGarment(class_name="footwear", text="shoe", visibility="unclear"),
            ],
            key1: [
                PersonGarment(
                    class_name="top", text="knit sweater, grey", visibility="clear"
                )
            ],
        },
        fail_for={key1} if fail_second else None,
    )


def _descriptions(report):
    results = [g for p in report.people for g in p.garments] + list(report.unassigned)
    return {
        r.garment.id: r.description.text if r.description else None for r in results
    }


@pytest.mark.parametrize("fail_second", [False, True])
def test_person_path_graph_report_equals_match_outfit_report(fake, fail_second):
    finding = _classed_finding(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    options = {"max_garments": 8}
    reference = World(
        finding,
        listings,
        person_describer=_person_describer(finding, photo, fail_second),
        **options,
    )
    graphed = World(
        finding,
        listings,
        person_describer=_person_describer(finding, photo, fail_second),
        **options,
    )

    expected = asyncio.run(reference.match_outfit()(photo))
    actual = asyncio.run(_run_graph(graphed, photo))

    assert actual == expected
    assert sorted(graphed.describer.calls) == sorted(reference.describer.calls)
    assert sorted(graphed.person_describer.calls) == sorted(
        reference.person_describer.calls
    )
    assert sorted(graphed.search.calls) == sorted(reference.search.calls)


def test_person_path_describes_matches_and_falls_back_for_the_rest(fake):
    finding = _classed_finding(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    world = World(
        finding,
        listings,
        max_garments=8,
        person_describer=_person_describer(finding, photo),
    )
    report = asyncio.run(_run_graph(world, photo))

    assert _descriptions(report) == {
        "top0": "tee, white",
        "pants0": "jeans, blue",
        "shoes0": "item shoes0",  # unclear: the per-garment describer
        "outer1": "knit sweater, grey",  # top and outer are interchangeable
        "bag1": "item bag1",  # not listed: the per-garment describer
        "other": "item other",  # no person: the per-garment describer
    }
    crops = {f.garment.id: crop_hash(f.crop) for f in finding.garments}
    assert sorted(d for d, _ in world.describer.calls) == sorted(
        crops[i] for i in ("shoes0", "bag1", "other")
    )
    assert len(world.person_describer.calls) == 2
    assert not any(note.endswith("crop-fragmentary") for note in report.notes)


def test_failed_person_call_falls_back_to_the_garment_describer(fake):
    finding = _classed_finding(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    world = World(
        finding,
        listings,
        max_garments=8,
        person_describer=_person_describer(finding, photo, fail_second=True),
    )
    report = asyncio.run(_run_graph(world, photo))
    described = _descriptions(report)
    assert described["outer1"] == "item outer1"
    assert described["bag1"] == "item bag1"
    assert described["top0"] == "tee, white"


def test_unclear_then_refused_by_the_garment_describer_is_crop_fragmentary(fake):
    finding = _classed_finding(fake)
    shoes = next(f for f in finding.garments if f.garment.id == "shoes0")
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    world = World(
        finding,
        listings,
        max_garments=8,
        person_describer=_person_describer(finding, photo),
        describer=lambda t: FakeDescriber(
            texts=t, visibility={crop_hash(shoes.crop): "partial"}
        ),
    )
    report = asyncio.run(_run_graph(world, photo))
    assert _descriptions(report)["shoes0"] is None
    assert "garment shoes0: crop-fragmentary" in report.notes


def test_person_path_off_sends_every_chosen_garment_to_the_garment_describer(fake):
    finding = _classed_finding(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    world = World(finding, listings, max_garments=8)
    report = asyncio.run(_run_graph(world, fake_photo(fake)))
    assert world.describe_people is None
    assert len(world.describer.calls) == 6
    assert all(text == f"item {gid}" for gid, text in _descriptions(report).items())


def test_person_path_state_never_contains_image_bytes(fake):
    finding = _classed_finding(fake)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    graph = World(
        finding,
        listings,
        max_garments=8,
        person_describer=_person_describer(finding, photo),
    ).graph()
    person_crops = [FakePersonCropper.bytes_for(photo, p.box) for p in finding.people]

    async def collect():
        values = [
            c async for c in graph.astream({"photo": photo}, stream_mode="values")
        ]
        updates = [
            c async for c in graph.astream({"photo": photo}, stream_mode="updates")
        ]
        return values, updates

    values, updates = asyncio.run(collect())
    for chunk in [*values[1:], *updates]:
        assert not _holds(chunk, photo.content)
        assert not any(_holds(chunk, crop) for crop in person_crops)
    assert updates[0]["find"]["photo"] is None
    assert updates[0]["find"]["descriptions"]["top0"].text == "tee, white"


def _ranked_world(fake):
    finding = fake_finding(fake, 1, 2, 1)
    listings = tuple(fake_listing(fake, i) for i in range(1, 6))
    return finding, listings, {"top_n": 2, "max_garments": 6}


def test_ranked_holds_every_scored_listing_and_matches_is_its_prefix(fake):
    finding, listings, options = _ranked_world(fake)
    world = World(finding, listings, **options)
    report = asyncio.run(_run_graph(world, fake_photo(fake)))
    garments = [g for p in report.people for g in p.garments] + list(report.unassigned)
    assert garments
    for result in garments:
        assert len(result.ranked) == 5
        assert [m.rank for m in result.ranked] == [1, 2, 3, 4, 5]
        assert len(result.matches) == 2
        assert result.matches == result.ranked[:2]
        key = world.search_case.key_for(result.description)
        assert result.search_key == key


def test_graph_and_match_outfit_agree_on_ranked(fake):
    finding, listings, options = _ranked_world(fake)
    photo = fake_photo(fake)
    expected = asyncio.run(World(finding, listings, **options).match_outfit()(photo))
    actual = asyncio.run(_run_graph(World(finding, listings, **options), photo))
    assert actual == expected
    assert expected.people[0].garments[0].ranked


def test_unsearched_garments_have_empty_ranked_and_no_key(fake):
    finding = fake_finding(fake, 2, 2, 1)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    photo = fake_photo(fake)
    for report in (
        asyncio.run(World(finding, listings, max_garments=1).match_outfit()(photo)),
        asyncio.run(_run_graph(World(finding, listings, max_garments=1), photo)),
    ):
        garments = [g for p in report.people for g in p.garments]
        garments += list(report.unassigned)
        skipped = [g for g in garments if g.description is None]
        assert skipped
        assert all(g.ranked == () and g.search_key is None for g in skipped)


def test_analyse_photo_returns_ranked_and_match_photo_stays_top_n(fake):
    finding, listings, options = _ranked_world(fake)
    photo = fake_photo(fake)
    report = asyncio.run(
        analyse_photo(World(finding, listings, **options).graph(), photo)
    )
    assert len(report.people[0].garments[0].ranked) == 5
    response = asyncio.run(
        match_photo(World(finding, listings, **options).graph(), photo)
    )
    expected = MatchResponse.from_report(report)
    assert response == expected
    first = response.people[0].garments[0]
    assert len(first.matches) == 2
