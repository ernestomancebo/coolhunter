import json
from decimal import Decimal

from coolhunter_api.domain.description import Description
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import (
    GarmentResult,
    Match,
    MatchReport,
    PersonResult,
    Versions,
)
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.testing import fake_garment, fake_person


def _report(fake):
    listing = Listing(
        title="Red coat",
        price=Decimal("19.90"),
        currency="USD",
        merchant=None,
        thumbnail_url="https://t.example/x",
        link="https://shop.example/x",
        position=1,
    )
    garment = fake_garment(fake, "0", person=0, class_name="coat").model_copy(
        update={"crop_ref": "secret-ref", "crop_hash": "secret-hash"}
    )
    with_match = GarmentResult(
        garment=garment,
        description=Description(text="red wool coat"),
        matches=(Match(listing=listing, score=0.9, rank=1),),
    )
    bare = GarmentResult(garment=fake_garment(fake, "1"), description=None, matches=())
    return MatchReport(
        people=(
            PersonResult(person=fake_person(fake, 0, 640, 480), garments=(with_match,)),
        ),
        unassigned=(bare,),
        notes=("a note",),
        versions=Versions(
            segmenter="seg",
            embedders=(("dino", "r1"),),
            vlm_model="vlm",
            search_engine="gs",
        ),
    )


def test_from_report_maps_every_field(fake):
    body = MatchResponse.from_report(_report(fake)).model_dump(by_alias=True)

    garment = body["people"][0]["garments"][0]
    assert garment["class"] == "coat"
    assert garment["description"] == "red wool coat"
    assert garment["matches"][0] == {
        "title": "Red coat",
        "price": "19.90",
        "currency": "USD",
        "merchant": None,
        "thumbnail_url": "https://t.example/x",
        "link": "https://shop.example/x",
        "score": 0.9,
    }
    assert set(garment["association"]) == {"status", "share", "reason"}
    assert body["unassigned"][0]["description"] is None
    assert body["unassigned"][0]["matches"] == []
    assert body["versions"]["embedders"] == [{"name": "dino", "revision": "r1"}]
    assert body["notes"] == ["a note"]


def test_from_report_drops_crop_refs_and_hashes(fake):
    text = json.dumps(
        MatchResponse.from_report(_report(fake)).model_dump(by_alias=True)
    )

    assert "crop" not in text
    assert "secret" not in text
