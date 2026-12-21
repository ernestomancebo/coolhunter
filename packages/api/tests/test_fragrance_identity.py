import pytest
from coolhunter_api.domain.fragrance import (
    Alternative,
    FragranceComparison,
    FragranceLookup,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
    NotePyramid,
    matches_identity,
)
from coolhunter_api.platform.errors import AppError, FragranceNotInIndex
from pydantic import ValidationError


def profile(name="Sauvage Eau de Parfum", concentration="EDP", **changes):
    fields = {
        "id": "dior-sauvage-edp",
        "house": "Dior",
        "name": name,
        "concentration": concentration,
    }
    return FragranceProfile(**(fields | changes))


def test_provider_id_equality_matches_whatever_the_name():
    assert matches_identity(
        profile(), FragranceRef(name="Other", provider_id="dior-sauvage-edp")
    )


def test_a_different_provider_id_never_matches():
    ref = FragranceRef(
        name="Sauvage Eau de Parfum", house="Dior", provider_id="dior-sauvage-edt"
    )
    assert not matches_identity(profile(), ref)


def test_house_and_name_with_the_same_concentration_match():
    ref = FragranceRef(name="Sauvage", house="Dior", concentration="EDP")
    assert matches_identity(profile(), ref)


def test_concentration_names_equal_their_codes():
    ref = FragranceRef(name="Sauvage", house="Dior", concentration="Eau de parfum")
    assert matches_identity(profile(), ref)
    assert matches_identity(
        profile(concentration="Eau de parfum"),
        FragranceRef(name="Sauvage", house="Dior", concentration="edp"),
    )


def test_a_different_concentration_does_not_match():
    ref = FragranceRef(name="Sauvage", house="Dior", concentration="EDT")
    assert not matches_identity(profile(), ref)


def test_a_concentration_written_in_the_ref_name_counts():
    edt = FragranceRef(name="Sauvage Eau de Toilette", house="Dior")
    assert not matches_identity(profile(), edt)
    assert matches_identity(
        profile("Sauvage Eau de Toilette", "EDT", id="dior-sauvage-edt"), edt
    )
    assert matches_identity(
        profile(), FragranceRef(name="Sauvage Eau de Parfum", house="Dior")
    )


def test_a_ref_name_and_field_that_disagree_do_not_match():
    ref = FragranceRef(
        name="Sauvage Eau de Toilette", house="Dior", concentration="EDP"
    )
    assert not matches_identity(profile(), ref)


def test_a_bare_ref_does_not_match_a_profile_whose_name_carries_a_concentration():
    ref = FragranceRef(name="Sauvage", house="Dior")
    assert not matches_identity(profile(), ref)
    assert not matches_identity(
        profile("Sauvage Eau de Toilette", "EDT", id="dior-sauvage-edt"), ref
    )
    assert not matches_identity(profile("Sauvage Parfum", "PARFUM"), ref)


def test_a_bare_ref_matches_a_profile_whose_name_has_no_concentration_word():
    ref = FragranceRef(name="Sauvage", house="Dior")
    assert matches_identity(profile("Sauvage", None), ref)
    assert matches_identity(profile("Sauvage", "EDP"), ref)


def test_casing_accents_and_punctuation_are_ignored():
    p = profile("Éau Sauvage Eau de Toilette", "EDT", house="Christian Dior")
    ref = FragranceRef(
        name="EAU  sauvage!", house="christian DIOR", concentration="edt"
    )
    assert matches_identity(p, ref)


def test_a_flanker_never_matches_the_base_name():
    elixir = profile("Sauvage Elixir", "Elixir", id="dior-sauvage-elixir")
    assert not matches_identity(elixir, FragranceRef(name="Sauvage", house="Dior"))
    assert not matches_identity(
        elixir, FragranceRef(name="Sauvage", house="Dior", concentration="EDP")
    )
    assert not matches_identity(
        profile(), FragranceRef(name="Sauvage Elixir", house="Dior")
    )
    assert matches_identity(elixir, FragranceRef(name="Sauvage Elixir", house="Dior"))


def test_a_different_house_does_not_match():
    ref = FragranceRef(name="Sauvage", house="Chanel", concentration="EDP")
    assert not matches_identity(profile(), ref)


def test_a_ref_without_a_house_matches_on_name_alone():
    ref = FragranceRef(name="Sauvage", concentration="EDP")
    assert matches_identity(profile(), ref)


def test_existing_profile_payloads_still_validate_with_new_fields_empty():
    legacy = FragranceProfile(
        id="scent-a",
        house="House",
        name="A",
        concentration="Eau de parfum",
        family="woody",
        accords=("woody",),
        key_notes=("cedar",),
        pyramid=NotePyramid(top=("lemon",), heart=None, base=("musk",)),
        occasions=("office",),
        projection=3,
        longevity=4,
        character="warm",
        source_url="https://10ml.com/x",
    )
    assert FragranceProfile.model_validate(legacy.model_dump()) == legacy
    bare = FragranceProfile(id="a", house="H", name="N")
    assert bare.year is None and bare.audience is None
    assert bare.seasons is None and bare.styles is None
    assert bare.other_versions is None


def test_new_profile_fields_validate_and_audience_is_closed():
    p = profile(
        year=2015,
        audience="men",
        seasons=("autumn",),
        styles=("fresh",),
        other_versions=("dior-sauvage-edt",),
    )
    assert p.audience == "men" and p.year == 2015
    with pytest.raises(ValidationError):
        profile(audience="kids")
    with pytest.raises(ValidationError):
        profile(unknown=1)


def test_the_new_types_are_frozen_and_strict():
    page = FragrancePage(items=(profile(),), next_cursor=None, total=None)
    with pytest.raises(ValidationError):
        page.total = 3
    with pytest.raises(ValidationError):
        FragranceLookup(status="maybe", profile=None)
    assert FragranceLookup(status="not_found", profile=None).profile is None
    alt = Alternative(
        profile_id="a", name="N", house="H", closeness="very close", why="same"
    )
    with pytest.raises(ValidationError):
        alt.why = "x"
    comparison = FragranceComparison(
        perfumes=(profile(),),
        shared_notes=("musk",),
        unique_notes={"a": ("rose",)},
        shared_accords=(),
        differences=(),
        closeness=None,
    )
    assert comparison.unique_notes["a"] == ("rose",)
    with pytest.raises(ValidationError):
        FragranceRef(name="x", extra=1)


def test_fragrance_not_in_index_is_an_app_error_and_not_an_outage():
    from coolhunter_api.platform.errors import FragranceCatalogUnavailable

    assert issubclass(FragranceNotInIndex, AppError)
    assert not issubclass(FragranceNotInIndex, FragranceCatalogUnavailable)
    assert FragranceNotInIndex.slug == "fragrance-not-in-index"
    assert FragranceNotInIndex.status == 404


def test_the_port_exposes_the_six_operations():
    from coolhunter_api.application.ports import FragranceDiscovery

    for name in ("recommend", "search", "similar", "alternatives", "get", "compare"):
        assert callable(getattr(FragranceDiscovery, name))


def test_cologne_and_extrait_de_parfum_name_their_concentrations():
    from coolhunter_api.domain.fragrance import names_concentration

    cologne = profile(name="Acqua Cologne", concentration="Cologne")
    assert matches_identity(cologne, FragranceRef(name="Acqua", concentration="EDC"))
    assert matches_identity(
        profile(name="Terre", concentration="Extrait de parfum"),
        FragranceRef(name="Terre", concentration="Extrait"),
    )
    assert names_concentration("Acqua Cologne")
    assert names_concentration("Terre Extrait de Parfum")
    assert names_concentration("Sauvage EDT")
    assert not names_concentration("Sauvage Elixir")


def test_the_concentration_map_matches_the_rest_adapters():
    from coolhunter_api.domain.fragrance import CONCENTRATIONS
    from coolhunter_api.infrastructure.tenml_catalog import _CONCENTRATIONS

    assert CONCENTRATIONS == _CONCENTRATIONS


def test_query_rejected_is_an_input_error_not_an_outage():
    from coolhunter_api.platform.errors import (
        FragranceCatalogUnavailable,
        FragranceQueryRejected,
    )

    assert issubclass(FragranceQueryRejected, AppError)
    assert not issubclass(FragranceQueryRejected, FragranceCatalogUnavailable)
    assert FragranceQueryRejected.slug == "fragrance-query-rejected"
    assert FragranceQueryRejected.status == 422


def test_provider_id_pattern():
    from coolhunter_api.domain.fragrance import is_provider_id

    assert is_provider_id("dior-sauvage-edp")
    assert not is_provider_id("")
    assert not is_provider_id("a b")
    assert not is_provider_id("x" * 121)
