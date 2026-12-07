from datetime import UTC, datetime, timedelta, timezone

import pytest
from coolhunter_api.application.cache_keys import (
    PERSON_PROMPT_VERSION,
    PROMPT_VERSION,
    SEARCH_SCHEMA_VERSION,
    crop_hash,
    description_key,
    embedding_key,
    person_garments_key,
    quota_period,
    search_key,
)
from coolhunter_api.domain.description import Description


def _key(text="red t shirt", gl="us", hl="en", engine="google_shopping", **kw):
    return search_key(Description(text=text), gl, hl, engine, **kw)


def test_search_key_ignores_description_formatting():
    assert _key("Red  T-Shirt!") == _key("red t shirt")


def test_search_key_changes_with_each_component():
    base = _key()
    assert _key(gl="gb") != base
    assert _key(hl="es") != base
    assert _key(engine="other") != base
    assert _key(schema=SEARCH_SCHEMA_VERSION + 1) != base


def test_search_key_holds_no_description_text():
    key = _key()
    assert "red" not in key
    assert key.startswith(f"search:v{SEARCH_SCHEMA_VERSION}:")


def test_crop_hash_is_stable_and_sensitive():
    assert crop_hash(b"abc") == crop_hash(b"abc")
    assert crop_hash(b"abc") != crop_hash(b"abd")
    assert len(crop_hash(b"abc")) == 64


def test_description_key_separates_hinted_and_plain():
    h = crop_hash(b"abc")
    assert description_key(h, True, "m") == f"description:p{PROMPT_VERSION}:m:hint:{h}"
    assert (
        description_key(h, False, "m") == f"description:p{PROMPT_VERSION}:m:plain:{h}"
    )
    assert description_key(h, True, "m") != description_key(h, False, "m")
    assert description_key(crop_hash(b"abd"), True, "m") != description_key(
        h, True, "m"
    )


def test_description_key_changes_with_the_model():
    h = crop_hash(b"abc")
    assert description_key(h, True, "gemma3:12b") != description_key(h, True, "other")


def test_embedding_key_changes_and_hides_url():
    url = "https://shop.example/img.jpg"
    base = embedding_key(url, "clip", "r1")
    assert base != embedding_key(url, "clip", "r2")
    assert base != embedding_key(url, "siglip", "r1")
    assert "shop.example" not in base
    assert base.startswith("embedding:clip:r1:")


def test_quota_period_uses_the_utc_month():
    assert quota_period(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)) == "2026-12"
    late = datetime(2026, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-2)))
    assert quota_period(late) == "2027-01"
    early = datetime(2027, 1, 1, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    assert quota_period(early) == "2026-12"


def test_naive_datetime_is_rejected():
    with pytest.raises(ValueError):
        quota_period(datetime(2026, 12, 1))


def test_description_key_changes_with_the_prompt_version():
    h = crop_hash(b"abc")
    assert description_key(h, True, "m", "1") != description_key(h, True, "m", "2")
    assert description_key(h, True, "m") == description_key(
        h, True, "m", PROMPT_VERSION
    )


def test_person_garments_key_changes_with_crop_model_and_prompt_version():
    h = crop_hash(b"person")
    base = person_garments_key(h, "m")
    assert base == f"person-garments:p{PERSON_PROMPT_VERSION}:m:{h}"
    assert base != person_garments_key(crop_hash(b"other"), "m")
    assert base != person_garments_key(h, "other-model")
    assert base != person_garments_key(h, "m", PERSON_PROMPT_VERSION + "x")
    assert base != description_key(h, False, "m")
