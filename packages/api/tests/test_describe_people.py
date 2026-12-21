"""DescribePeople: one person call, matching to segmenter garments, fallbacks and cache."""

import asyncio
from datetime import UTC, datetime

import pytest
import structlog.testing
from coolhunter_api.application.cache_keys import crop_hash, person_garments_key
from coolhunter_api.application.describe_people import DescribePeople, attach
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Association, Garment, Outfit, PersonGarment
from coolhunter_api.domain.photo import Box, Person
from coolhunter_api.testing import (
    FakeClock,
    FakePersonCropper,
    FakePersonDescriber,
    InMemoryCache,
    fake_photo,
)
from pydantic import ValidationError

MODEL = "person-model"


def pg(class_name, text, visibility="clear"):
    return PersonGarment(class_name=class_name, text=text, visibility=visibility)


def garment(id, class_name, score, person=0):
    association = (
        Association(status="unknown", person=None, share=0.0, reason="no overlap")
        if person is None
        else Association(status="assigned", person=person, share=1.0, reason="inside")
    )
    return Garment(
        id=id,
        class_name=class_name,
        score=score,
        box=Box(x1=0, y1=0, x2=10, y2=10),
        polygon=((0.0, 0.0), (10.0, 0.0), (10.0, 10.0)),
        region="upper",
        association=association,
        crop_ref=f"ref-{id}",
        crop_hash=f"hash-{id}",
    )


def person(index):
    return Person(
        index=index, box=Box(x1=10 * index, y1=0, x2=10 * index + 50, y2=90), score=0.9
    )


def texts(described):
    return {k: v.text for k, v in described.items()}


# attach: the matching rules


def test_same_class_is_matched():
    out = attach(
        [garment("a", "pants", 0.9)], [pg("pants", "straight jeans, blue")], 60
    )
    assert texts(out) == {"a": "straight jeans, blue"}


def test_top_and_outer_are_interchangeable():
    out = attach([garment("a", "outer", 0.9)], [pg("top", "knit sweater, grey")], 60)
    assert texts(out) == {"a": "knit sweater, grey"}


def test_exact_class_wins_over_an_interchangeable_one():
    garments = [garment("t", "top", 0.9), garment("o", "outer", 0.8)]
    listed = [pg("outer", "denim jacket, blue"), pg("top", "tee, white")]
    out = attach(garments, listed, 60)
    assert texts(out) == {"t": "tee, white", "o": "denim jacket, blue"}


def test_higher_score_takes_the_first_listed_item_of_its_class():
    garments = [garment("low", "top", 0.4), garment("high", "top", 0.9)]
    listed = [pg("top", "shirt, white"), pg("top", "tee, black")]
    out = attach(garments, listed, 60)
    assert texts(out) == {"high": "shirt, white", "low": "tee, black"}


def test_an_item_with_no_segmenter_garment_is_dropped():
    out = attach(
        [garment("a", "pants", 0.9)],
        [pg("footwear", "white sneakers"), pg("pants", "jeans, blue")],
        60,
    )
    assert texts(out) == {"a": "jeans, blue"}


def test_extra_garments_get_no_description():
    garments = [garment("a", "bag", 0.9), garment("b", "bag", 0.5)]
    out = attach(garments, [pg("bag", "tote bag, black")], 60)
    assert texts(out) == {"a": "tote bag, black"}


def test_partial_is_accepted_and_unclear_is_rejected():
    garments = [garment("a", "pants", 0.9), garment("b", "bag", 0.8)]
    listed = [pg("pants", "jeans, blue", "partial"), pg("bag", "a bag", "unclear")]
    assert texts(attach(garments, listed, 60)) == {"a": "jeans, blue"}


def test_text_is_shortened_to_max_chars():
    out = attach(
        [garment("a", "top", 0.9)], [pg("top", "linen shirt, white, loose")], 13
    )
    assert texts(out) == {"a": "linen shirt"}


def test_text_that_shortens_to_nothing_is_rejected():
    out = attach([garment("a", "top", 0.9)], [pg("top", " ... ")], 60)
    assert out == {}


def test_person_garment_class_must_be_one_of_ours():
    with pytest.raises(ValidationError):
        pg("watch", "steel watch")


# DescribePeople: the use case


class Setup:
    def __init__(self, describer=None, prompt_version=None, max_chars=60):
        self.clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
        self.cache = InMemoryCache(self.clock)
        self.cropper = FakePersonCropper()
        self.describer = describer or FakePersonDescriber()
        extra = {} if prompt_version is None else {"prompt_version": prompt_version}
        self.use_case = DescribePeople(
            self.describer, self.cropper, self.cache, max_chars, 3600, MODEL, **extra
        )

    def run(self, photo, outfits, chosen, gate=None):
        async def go():
            return await self.use_case(
                photo, outfits, chosen, gate or asyncio.Semaphore(4)
            )

        return asyncio.run(go())


def crop_key(photo, who):
    return crop_hash(FakePersonCropper.bytes_for(photo, who.box))


def test_one_call_per_person_and_matches_attach(fake):
    photo = fake_photo(fake)
    p0, p1 = person(0), person(1)
    a, b = garment("a", "top", 0.9, 0), garment("b", "pants", 0.8, 0)
    c = garment("c", "bag", 0.7, 1)
    describer = FakePersonDescriber(
        garments={
            crop_key(photo, p0): [pg("top", "tee, white"), pg("pants", "jeans, blue")],
            crop_key(photo, p1): [pg("bag", "tote bag, black")],
        }
    )
    setup = Setup(describer)
    outfits = [Outfit(person=p0, garments=(a, b)), Outfit(person=p1, garments=(c,))]
    result = setup.run(photo, outfits, [a, b, c])
    assert texts(result.descriptions) == {
        "a": "tee, white",
        "b": "jeans, blue",
        "c": "tote bag, black",
    }
    assert result.fallback == ()
    assert len(describer.calls) == 2
    assert {d for d, _ in describer.calls} == {crop_key(photo, p0), crop_key(photo, p1)}
    assert all(m == 60 for _, m in describer.calls)


def test_unmatched_unclear_and_unassigned_fall_back_in_chosen_order(fake):
    photo = fake_photo(fake)
    p0 = person(0)
    top = garment("top", "top", 0.95)
    bag = garment("bag", "bag", 0.9)
    shoes = garment("shoes", "footwear", 0.85)
    other = garment("other", "pants", 0.8, person=None)
    describer = FakePersonDescriber(
        default=[
            pg("top", "tee, white"),
            pg("bag", "bag", "unclear"),
            pg("headwear", "cap, red"),
        ]
    )
    setup = Setup(describer)
    outfits = [Outfit(person=p0, garments=(top, bag, shoes))]
    result = setup.run(photo, outfits, [top, bag, shoes, other])
    assert texts(result.descriptions) == {"top": "tee, white"}
    assert [g.id for g in result.fallback] == ["bag", "shoes", "other"]


def test_failed_person_call_falls_back_for_that_person_only(fake):
    photo = fake_photo(fake)
    p0, p1 = person(0), person(1)
    a, b = garment("a", "top", 0.9, 0), garment("b", "top", 0.8, 1)
    describer = FakePersonDescriber(
        default=[pg("top", "tee, white")], fail_for={crop_key(photo, p0)}
    )
    setup = Setup(describer)
    outfits = [Outfit(person=p0, garments=(a,)), Outfit(person=p1, garments=(b,))]
    with structlog.testing.capture_logs() as logs:
        result = setup.run(photo, outfits, [a, b])
    assert texts(result.descriptions) == {"b": "tee, white"}
    assert [g.id for g in result.fallback] == ["a"]
    assert {"event": "person_not_described", "error_type": "DescriberFailed"} in [
        {k: v for k, v in log.items() if k != "log_level"} for log in logs
    ]


def test_an_unexpected_error_falls_back_and_logs_the_type_only(fake):
    class Broken:
        model_id = "broken"

        async def describe(self, person_crop, max_chars):
            raise RuntimeError("secret detail")

    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    setup = Setup(Broken())
    with structlog.testing.capture_logs() as logs:
        result = setup.run(photo, [Outfit(person=person(0), garments=(a,))], [a])
    assert result.descriptions == {}
    assert [g.id for g in result.fallback] == ["a"]
    assert [log["event"] for log in logs] == ["person_not_described"]
    assert logs[0]["error_type"] == "RuntimeError"
    assert "secret detail" not in repr(logs)


def test_people_without_chosen_garments_are_not_described(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9, 0)
    skipped = garment("s", "top", 0.1, 1)
    setup = Setup(FakePersonDescriber(default=[pg("top", "tee, white")]))
    outfits = [
        Outfit(person=person(0), garments=(a,)),
        Outfit(person=person(1), garments=(skipped,)),
        Outfit(person=person(2), garments=()),
    ]
    result = setup.run(photo, outfits, [a])
    assert texts(result.descriptions) == {"a": "tee, white"}
    assert setup.cropper.calls == [person(0).box]
    assert len(setup.describer.calls) == 1


def test_cache_hit_skips_the_call(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    setup = Setup(FakePersonDescriber(default=[pg("top", "linen shirt, white")]))
    first = setup.run(photo, outfits, [a])
    second = setup.run(photo, outfits, [a])
    assert first == second
    assert len(setup.describer.calls) == 1
    key = person_garments_key(crop_key(photo, person(0)), MODEL)
    assert [k for k, _, ttl in setup.cache.sets] == [key]
    assert setup.cache.sets[0][2] == 3600


def test_cached_raw_text_is_shortened_by_the_current_max_chars(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    setup = Setup(FakePersonDescriber(default=[pg("top", "linen shirt, white")]))
    setup.run(photo, outfits, [a])
    narrow = DescribePeople(
        setup.describer, setup.cropper, setup.cache, 13, 3600, MODEL
    )
    result = asyncio.run(narrow(photo, outfits, [a], asyncio.Semaphore(1)))
    assert texts(result.descriptions) == {"a": "linen shirt"}
    assert len(setup.describer.calls) == 1


def test_a_prompt_version_change_misses_the_cache(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    describer = FakePersonDescriber(default=[pg("top", "tee, white")])
    old = Setup(describer)
    old.run(photo, outfits, [a])
    new = DescribePeople(
        describer, old.cropper, old.cache, 60, 3600, MODEL, prompt_version="next"
    )
    asyncio.run(new(photo, outfits, [a], asyncio.Semaphore(1)))
    assert len(describer.calls) == 2


def test_a_model_change_misses_the_cache(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    describer = FakePersonDescriber(default=[pg("top", "tee, white")])
    old = Setup(describer)
    old.run(photo, outfits, [a])
    new = DescribePeople(describer, old.cropper, old.cache, 60, 3600, "other-model")
    asyncio.run(new(photo, outfits, [a], asyncio.Semaphore(1)))
    assert len(describer.calls) == 2


def test_a_corrupt_cache_entry_reads_as_a_miss(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    setup = Setup(FakePersonDescriber(default=[pg("top", "tee, white")]))
    key = person_garments_key(crop_key(photo, person(0)), MODEL)
    asyncio.run(setup.cache.set(key, "not json", 3600))
    result = setup.run(photo, outfits, [a])
    assert texts(result.descriptions) == {"a": "tee, white"}
    assert len(setup.describer.calls) == 1


def test_a_failed_call_is_not_cached(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    outfits = [Outfit(person=person(0), garments=(a,))]
    describer = FakePersonDescriber(fail_for={crop_key(photo, person(0))})
    setup = Setup(describer)
    setup.run(photo, outfits, [a])
    setup.run(photo, outfits, [a])
    assert setup.cache.sets == []
    assert len(describer.calls) == 2


def test_person_calls_respect_the_gate(fake):
    class Probe:
        model_id = "probe"

        def __init__(self):
            self.live = 0
            self.peak = 0

        async def describe(self, person_crop, max_chars):
            self.live += 1
            self.peak = max(self.peak, self.live)
            for _ in range(3):
                await asyncio.sleep(0)
            self.live -= 1
            return ()

    photo = fake_photo(fake)
    people = [person(i) for i in range(5)]
    garments = [garment(f"g{i}", "top", 0.9, i) for i in range(5)]
    outfits = [Outfit(person=p, garments=(g,)) for p, g in zip(people, garments)]
    probe = Probe()
    setup = Setup(probe)
    setup.run(photo, outfits, garments, gate=asyncio.Semaphore(2))
    assert probe.peak == 2


def test_descriptions_are_description_values(fake):
    photo = fake_photo(fake)
    a = garment("a", "top", 0.9)
    setup = Setup(FakePersonDescriber(default=[pg("top", "tee, white")]))
    result = setup.run(photo, [Outfit(person=person(0), garments=(a,))], [a])
    assert result.descriptions == {"a": Description(text="tee, white")}
