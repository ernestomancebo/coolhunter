import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application import cache_keys
from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.ports import Described
from coolhunter_api.platform.errors import CropExpired, CropFragmentary, DescriberFailed
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    InMemoryCache,
    InMemoryCropStore,
    fake_garment,
)

CROP = b"crop-bytes"
MODEL = "test-model"


def build(describer, hint=False, max_chars=200):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    cache = InMemoryCache(clock)
    crops = InMemoryCropStore(clock)
    use_case = DescribeGarment(describer, cache, crops, max_chars, 3600, hint, MODEL)
    return use_case, cache, crops, clock


def stored_garment(fake, crops, crop=CROP):
    ref = asyncio.run(crops.put(crop, 600))
    garment = fake_garment(fake, "g", person=0, class_name="shirt")
    return garment.model_copy(
        update={"crop_ref": ref, "crop_hash": cache_keys.crop_hash(crop)}
    )


def test_second_call_hits_the_cache(fake):
    describer = FakeDescriber()
    use_case, _, crops, _ = build(describer)
    garment = stored_garment(fake, crops)
    first = asyncio.run(use_case(garment))
    second = asyncio.run(use_case(garment))
    assert first == second
    assert len(describer.calls) == 1


def test_cache_hit_skips_the_crop_store(fake):
    describer = FakeDescriber()
    use_case, _, crops, clock = build(describer)
    garment = stored_garment(fake, crops)
    asyncio.run(use_case(garment))
    clock.advance(601)
    assert asyncio.run(use_case(garment)).text == "red cotton t-shirt"
    assert len(describer.calls) == 1


def test_class_hint_is_passed_only_when_enabled(fake):
    hinted = FakeDescriber()
    plain = FakeDescriber()
    use_hint, _, crops, _ = build(hinted, hint=True)
    use_plain, _, plain_crops, _ = build(plain, hint=False)
    asyncio.run(use_hint(stored_garment(fake, crops)))
    asyncio.run(use_plain(stored_garment(fake, plain_crops)))
    digest = cache_keys.crop_hash(CROP)
    assert hinted.calls == [(digest, "shirt")]
    assert plain.calls == [(digest, None)]


def test_hint_settings_use_different_cache_entries(fake):
    describer = FakeDescriber()
    use_hint, cache, crops, _ = build(describer, hint=True)
    garment = stored_garment(fake, crops)
    asyncio.run(use_hint(garment))
    use_plain = DescribeGarment(describer, cache, crops, 200, 3600, False, MODEL)
    asyncio.run(use_plain(garment))
    assert len(describer.calls) == 2
    keys = {key for key, _, _ in cache.sets}
    digest = cache_keys.crop_hash(CROP)
    assert keys == {
        cache_keys.description_key(digest, True, MODEL),
        cache_keys.description_key(digest, False, MODEL),
    }


def test_a_model_change_does_not_serve_old_descriptions(fake):
    describer = FakeDescriber()
    old, cache, crops, _ = build(describer)
    garment = stored_garment(fake, crops)
    asyncio.run(old(garment))
    new = DescribeGarment(describer, cache, crops, 200, 3600, False, "other-model")
    asyncio.run(new(garment))
    assert len(describer.calls) == 2


def test_long_answer_is_cut_at_a_word(fake):
    long_text = " ".join(["cotton"] * 60)[:300]
    assert len(long_text) == 300
    use_case, cache, crops, _ = build(FakeDescriber(default=long_text))
    description = asyncio.run(use_case(stored_garment(fake, crops)))
    assert len(description.text) <= 200
    assert description.text.split(" ")[-1] == "cotton"
    assert cache.sets[0][1] == description.text
    assert cache.sets[0][2] == 3600


def test_expired_crop_raises(fake):
    describer = FakeDescriber()
    use_case, _, crops, clock = build(describer)
    garment = stored_garment(fake, crops)
    clock.advance(601)
    with pytest.raises(CropExpired):
        asyncio.run(use_case(garment))
    assert describer.calls == []


@pytest.mark.parametrize("missing", ["crop_ref", "crop_hash"])
def test_garment_without_a_crop_or_hash_raises_crop_expired(fake, missing):
    describer = FakeDescriber()
    use_case, cache, crops, _ = build(describer)
    garment = stored_garment(fake, crops).model_copy(update={missing: None})
    with pytest.raises(CropExpired):
        asyncio.run(use_case(garment))
    assert describer.calls == []
    assert cache.sets == []


def test_whitespace_answer_raises_and_caches_nothing(fake):
    use_case, cache, crops, _ = build(FakeDescriber(default="  \n\t "))
    with pytest.raises(DescriberFailed):
        asyncio.run(use_case(stored_garment(fake, crops)))
    assert cache.sets == []


def test_describer_failure_propagates_and_caches_nothing(fake):
    failing = FakeDescriber(fail_for={cache_keys.crop_hash(CROP)})
    use_case, cache, crops, _ = build(failing)
    with pytest.raises(DescriberFailed):
        asyncio.run(use_case(stored_garment(fake, crops)))
    assert cache.sets == []


def test_partial_crop_raises_crop_fragmentary_and_is_not_cached(fake):
    describer = FakeDescriber(visibility={cache_keys.crop_hash(CROP): "partial"})
    use_case, cache, crops, _ = build(describer)
    with pytest.raises(CropFragmentary):
        asyncio.run(use_case(stored_garment(fake, crops)))
    assert cache.sets == []


def test_clear_crop_is_cached(fake):
    describer = FakeDescriber()
    use_case, cache, crops, _ = build(describer)
    garment = stored_garment(fake, crops)
    asyncio.run(use_case(garment))
    asyncio.run(use_case(garment))
    assert len(cache.sets) == 1
    assert len(describer.calls) == 1


def test_described_visibility_is_validated():
    assert Described(text="x", visibility="unclear").visibility == "unclear"
    with pytest.raises(ValueError):
        Described(text="x", visibility="blurry")
