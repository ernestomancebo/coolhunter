"""The fragrances chat part: ids, names, our reasons, and nothing the provider wrote."""

import json

import pytest
from coolhunter_api.application.fragrance_advisor import (
    FragranceAnswer,
    FragranceRequest,
    InspectedFragrance,
    RankedFragrance,
)
from coolhunter_api.application.fragrance_part import (
    FRAGRANCE_PART_VERSION,
    compare_part,
    results_part,
)
from coolhunter_api.domain.fragrance import FragranceProfile, NotePyramid

SEARCH = "a" * 32


def profile(id="p1", **changes):
    values = {
        "id": id,
        "house": "Maison",
        "name": f"Name {id}",
        "concentration": "EDP",
        "key_notes": ("PROVIDER-KEY-NOTE",),
        "pyramid": NotePyramid(top=("PROVIDER-PYRAMID",)),
        "character": "PROVIDER CHARACTER TEXT",
        "source_url": "https://10ml.com/secret-link",
        **changes,
    }
    return FragranceProfile(**values)


def ranked(id="p1", reasons=("matches the bergamot you like",)):
    return RankedFragrance(
        profile=profile(id), reasons=reasons, projection_label="Prominent"
    )


def answer(*items, **changes):
    return FragranceAnswer(status="results", items=items, **changes)


def test_results_part_holds_ids_names_reasons_and_nothing_provider_written():
    part = results_part(
        answer(ranked(), taste_used=("the scents you told us",), generic=True),
        FragranceRequest(mode="recommend"),
        search_id=SEARCH,
    )
    assert part == {
        "v": FRAGRANCE_PART_VERSION,
        "kind": "results",
        "search_id": SEARCH,
        "title": "Fragrance picks",
        "items": [
            {
                "id": "p1",
                "house": "Maison",
                "name": "Name p1",
                "concentration": "EDP",
                "reasons": ["matches the bergamot you like"],
                "status": "found",
            }
        ],
        "taste_used": ["the scents you told us"],
        "generic": True,
        "relaxed": False,
        "nothing_matched": False,
    }
    text = json.dumps(part)
    for leaked in ("PROVIDER", "secret-link", "10ml.com"):
        assert leaked not in text


def test_title_is_built_from_enums_only():
    request = FragranceRequest(
        mode="search",
        description="something for my ex",
        liked_notes=("oud",),
        occasion="office",
        season="winter",
    )
    part = results_part(answer(ranked()), request, search_id=SEARCH)
    assert part is not None
    assert part["title"] == "Fragrance picks for office, winter"
    assert "ex" not in str(part["title"]).split()
    assert "oud" not in json.dumps(part)


def test_title_for_similar_names_nothing_the_person_said():
    request = FragranceRequest(
        mode="similar", like={"name": "Secret Name", "house": "Secret House"}
    )
    part = results_part(answer(ranked()), request, search_id=SEARCH)
    assert part is not None
    assert part["title"] == "Fragrances like the one you named"
    assert "Secret" not in json.dumps(part)


def test_title_is_capped():
    request = FragranceRequest(
        mode="recommend", occasion="special occasion", season="winter", audience="men"
    )
    part = results_part(answer(ranked()), request, search_id=SEARCH)
    assert part is not None and len(part["title"]) <= 120


@pytest.mark.parametrize(
    "status",
    ["not_in_index", "needs_question", "fragrance_free", "unavailable"],
)
def test_no_part_without_results(status):
    request = FragranceRequest(mode="recommend")
    assert (
        results_part(
            FragranceAnswer(status=status, items=(ranked(),)),
            request,
            search_id=SEARCH,
        )
        is None
    )


def test_no_part_for_results_with_no_items():
    assert (
        results_part(answer(), FragranceRequest(mode="recommend"), search_id=SEARCH)
        is None
    )


def inspected(id, status="found", compared=True, **changes):
    return InspectedFragrance(
        status=status,
        profile=profile(id) if status != "not_in_index" else None,
        in_comparison=compared,
        **changes,
    )


def test_compare_part_keeps_compared_items_only():
    items = (
        inspected("p1"),
        InspectedFragrance(status="not_in_index"),
        inspected("p2", "other_version", compared=False),
        inspected("p3"),
        inspected("p4"),
        inspected("p5"),
    )
    part = compare_part(items, search_id=SEARCH)
    assert part is not None
    assert [i["id"] for i in part["items"]] == ["p1", "p3", "p4"]
    assert part["title"] == "Comparing 3 fragrances"
    assert part["kind"] == "compare" and part["v"] == 1


def test_compare_part_needs_two_compared_items():
    items = (inspected("p1"), inspected("p2", "other_version", compared=False))
    assert compare_part(items, search_id=SEARCH) is None
    assert compare_part((), search_id=SEARCH) is None


def test_compare_part_keeps_the_first_item_per_id():
    part = compare_part(
        (inspected("p1"), inspected("p1"), inspected("p2")), search_id=SEARCH
    )
    assert part is not None
    assert [i["id"] for i in part["items"]] == ["p1", "p2"]
    assert part["title"] == "Comparing 2 fragrances"


def test_compare_part_is_none_for_one_id_twice():
    assert compare_part((inspected("p1"), inspected("p1")), search_id=SEARCH) is None


def test_compare_part_carries_conflicts_and_assumed_status():
    part = compare_part(
        (
            inspected(
                "p1", "assumed_concentration", conflicts=("has oud, which you avoid",)
            ),
            inspected("p2"),
        ),
        search_id=SEARCH,
    )
    assert part is not None
    first, second = part["items"]
    assert first["status"] == "assumed_concentration"
    assert first["conflicts"] == ["has oud, which you avoid"]
    assert second["status"] == "found" and second["conflicts"] == []
    assert first["reasons"] == []
    assert part["title"] == "Comparing 2 fragrances"
    assert "PROVIDER" not in json.dumps(part)
