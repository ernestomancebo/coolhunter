from datetime import UTC, datetime
from decimal import Decimal

import pytest
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from pydantic import ValidationError

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def _listing(**kw):
    base = {
        "id": "a",
        "title": "t",
        "price": Decimal(10),
        "currency": "USD",
        "merchant": None,
        "link": "https://x",
        "rank": 1,
        "score": None,
    }
    return StoredListing(**{**base, **kw})


def test_budget_needs_exactly_one_limit():
    assert Budget(band_index=2).garment_id is None
    assert Budget(garment_id=1, max_price=Decimal(50)).band_index is None
    with pytest.raises(ValidationError):
        Budget(garment_id=1)
    with pytest.raises(ValidationError):
        Budget(band_index=1, max_price=Decimal(5))
    with pytest.raises(ValidationError):
        Budget(band_index=4)
    with pytest.raises(ValidationError):
        Budget(max_price=Decimal(0))


@pytest.mark.parametrize(
    "kw", [{"id": ""}, {"price": Decimal(0)}, {"rank": 0}, {"price": Decimal(-1)}]
)
def test_stored_listing_rejects_nonsense(kw):
    with pytest.raises(ValidationError):
        _listing(**kw)


def test_stored_listing_allows_no_price():
    assert _listing(price=None).price is None


def test_stored_garment_checks():
    ok = {
        "id": 0,
        "person_label": "p",
        "class_name": "shirt",
        "description": None,
        "status": "found",
        "listing_ids": (),
    }
    StoredGarment(**ok)
    for bad in ({"id": -1}, {"person_label": ""}):
        with pytest.raises(ValidationError):
            StoredGarment(**{**ok, **bad})


def test_texts_must_not_be_empty():
    with pytest.raises(ValidationError):
        Correction(garment_id=1, text="", at=NOW)
    with pytest.raises(ValidationError):
        ChatMessage(role="person", text="", at=NOW)
