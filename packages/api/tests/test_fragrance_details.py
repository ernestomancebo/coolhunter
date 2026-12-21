import asyncio

import pytest
from coolhunter_api.application.fragrance_details import (
    FragranceDetails,
    FragranceDetailService,
)
from coolhunter_api.domain.fragrance import (
    FragranceLookup,
    FragranceProfile,
    NotePyramid,
)
from coolhunter_api.platform.errors import FragranceCatalogUnavailable
from coolhunter_api.testing import FakeFragranceDiscovery


def _profile(id_="p1", **updates) -> FragranceProfile:
    fields = {
        "id": id_,
        "house": "Maison",
        "name": "Nuit",
        "key_notes": ("rose", "oud"),
        "accords": ("floral",),
        "projection": 4,
        "year": 2019,
        "audience": "unisex",
        "source_url": "https://10ml.com/p/nuit",
        "character": "A hushed, smoky bedroom of velvet",
    }
    return FragranceProfile(**{**fields, **updates})


def _found(profile: FragranceProfile) -> FragranceLookup:
    return FragranceLookup(status="found", profile=profile)


def _service(**lookups) -> tuple[FragranceDetailService, FakeFragranceDiscovery]:
    fake = FakeFragranceDiscovery(lookups=lookups)
    return FragranceDetailService(fake), fake


def _details(service, ids):
    return asyncio.run(service.details(ids))


def test_details_returns_notes_url_and_nothing_provider_written():
    service, _ = _service(p1=_found(_profile()))

    [one] = _details(service, ["p1"])

    assert one.id == "p1"
    assert one.notes == ("rose", "oud")
    assert one.accords == ("floral",)
    assert one.projection_label is not None
    assert one.year == 2019
    assert one.audience == "unisex"
    assert one.url == "https://10ml.com/p/nuit"
    dumped = one.model_dump_json()
    assert "smoky" not in dumped
    assert not {"character", "differences", "closeness"} & set(
        FragranceDetails.model_fields
    )


def test_a_failed_id_is_left_out_and_the_rest_returned():
    service, _ = _service(
        p1=_found(_profile("p1")),
        p2=FragranceCatalogUnavailable("down"),
        p3=_found(_profile("p3")),
    )

    result = _details(service, ["p1", "p2", "p3", "unknown"])

    assert [d.id for d in result] == ["p1", "p3"]


def test_more_than_six_ids_refused():
    service, fake = _service()

    with pytest.raises(ValueError):
        _details(service, [f"p{i}" for i in range(7)])
    assert fake.calls == []


def test_a_non_10ml_url_is_dropped():
    service, _ = _service(
        p1=_found(_profile("p1", source_url="http://10ml.com/p/x")),
        p2=_found(_profile("p2", source_url="https://evil.example/p/x")),
        p3=_found(_profile("p3", source_url="https://10ml.com.evil.example/x")),
        p4=_found(_profile("p4", source_url="javascript:alert(1)")),
    )

    result = _details(service, ["p1", "p2", "p3", "p4"])

    assert [d.url for d in result] == [None, None, None, None]


def test_notes_fall_back_to_the_pyramid_capped_and_deduplicated():
    pyramid = NotePyramid(
        top=("Bergamot", "Lemon"), heart=("bergamot", "Rose"), base=("Musk", "Amber")
    )
    service, _ = _service(p1=_found(_profile(key_notes=None, pyramid=pyramid)))

    [one] = _details(service, ["p1"])

    assert one.notes == ("Bergamot", "Lemon", "Rose", "Musk", "Amber")


def test_text_is_clipped_like_the_model_lines():
    long = "x" * 200
    service, _ = _service(p1=_found(_profile(key_notes=(long,), accords=(long,))))

    [one] = _details(service, ["p1"])

    assert len(one.notes[0]) == 80
    assert len(one.accords[0]) == 80


def test_order_is_kept_and_lookups_go_by_provider_id():
    service, fake = _service(p1=_found(_profile("p1")), p2=_found(_profile("p2")))

    result = _details(service, ["p2", "p1"])

    assert [d.id for d in result] == ["p2", "p1"]
    assert sorted(ref.provider_id for _, ref in fake.calls) == ["p1", "p2"]
