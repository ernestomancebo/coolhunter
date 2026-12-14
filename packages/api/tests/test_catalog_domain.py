import asyncio
from decimal import Decimal

import pytest
from coolhunter_api.application.ports import CatalogSearch
from coolhunter_api.domain.catalog import (
    PRODUCT_ID,
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    Gone,
    ProductRef,
)
from coolhunter_api.testing import FakeCatalog
from pydantic import ValidationError


def _product(product_id: str) -> CatalogProduct:
    variant = CatalogVariant(
        id=f"{product_id}-v1",
        title="Test jacket",
        price=Decimal("49.90"),
        currency="EUR",
        available=True,
        seller="Test shop",
        url="https://example.test/p",
        options={"Size": "M"},
    )
    return CatalogProduct(
        id=product_id, title="Test jacket", image_url=None, variants=(variant,)
    )


def test_filters_reject_bad_country():
    with pytest.raises(ValidationError):
        CatalogFilters(country="usa")


def test_product_id_pattern():
    assert PRODUCT_ID.match("gid://shopify/p/abc")
    assert not PRODUCT_ID.match("https://x")
    assert not PRODUCT_ID.match("gid://shopify/Product/1")


def test_fake_catalog_records_and_answers():
    known = _product("gid://shopify/p/test-1")
    first = CatalogPage(products=(known,), cursor="next")
    fake = FakeCatalog(pages=[first], known={known.id: known})
    assert isinstance(fake, CatalogSearch)
    filters = CatalogFilters(country="ES")

    page = asyncio.run(fake.search("jacket", filters, None))
    assert page == first
    assert asyncio.run(fake.search("jacket", filters, "next")).products == ()
    assert fake.searches == [("jacket", filters, None), ("jacket", filters, "next")]

    refs = [
        ProductRef(product_id=known.id, variant_id=None),
        ProductRef(product_id="gid://shopify/p/missing", variant_id=None),
    ]
    result = asyncio.run(fake.lookup(refs, "ES"))
    assert result == (known, Gone(ref=refs[1]))
    assert fake.lookups == [tuple(refs)]
