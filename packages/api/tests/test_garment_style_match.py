"""Deterministic garment style ranking from title and variant evidence.

Fixtures are invented; nothing here is a recorded provider response.
"""

from decimal import Decimal

from coolhunter_api.domain.catalog import (
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
)
from coolhunter_api.domain.clothing_preferences import ClothingKey
from coolhunter_api.domain.garment_style_match import (
    VOCABULARY_VERSION,
    GarmentEvidence,
    GarmentRankContext,
    RankPreference,
    StyleMatch,
    garment_evidence,
    query_terms,
    score_garment,
)
from coolhunter_api.domain.style_quiz import Affinity


def _variant(**options: str) -> CatalogVariant:
    return CatalogVariant(
        id="gid://shopify/p/x/v1",
        title="v",
        price=Decimal(50),
        currency="USD",
        available=True,
        seller="Leather Lane Boutique",
        url="https://example.test/p",
        options=options,
    )


def _product(title: str, variant: CatalogVariant | None = None) -> CatalogProduct:
    return CatalogProduct(
        id="gid://shopify/p/x",
        title=title,
        image_url=None,
        variants=() if variant is None else (variant,),
    )


def evidence_for(title: str, **options: str) -> GarmentEvidence:
    variant = _variant(**options) if options else None
    return garment_evidence(_product(title, variant), variant)


def _context(*prefs: RankPreference, affinities=(), mode="style", season=None):
    return GarmentRankContext(
        season=season, preferences=prefs, affinities=affinities, mode=mode
    )


def _direct(category, value, polarity="like"):
    return RankPreference(
        category=category, value=value, polarity=polarity, source="direct"
    )


def _quiz(category, value, polarity="like"):
    return RankPreference(
        category=category, value=value, polarity=polarity, source="quiz"
    )


request = GarmentRequest(description="jacket")
verified_request = GarmentRequest(description="jacket", verified_exclusions=True)
unknown_evidence = evidence_for("Jacket")
leather_evidence = evidence_for("Black leather jacket")
exclude_leather = _context(_direct("material", "leather", "exclude"))
context = _context(_direct("material", "leather"))
dramatic_leather_context = _context(
    _direct("material", "leather"),
    affinities=(Affinity(archetype="dramatic", percent=60.0),),
)


def test_the_vocabulary_is_versioned():
    assert VOCABULARY_VERSION == 1


def test_leather_outranks_cotton_for_a_dramatic_leather_lover():
    assert (
        score_garment(
            evidence_for("black leather jacket"), dramatic_leather_context, request
        ).score
        > score_garment(
            evidence_for("black cotton jacket"), dramatic_leather_context, request
        ).score
    )


def test_missing_evidence_is_neutral_and_gives_no_reasons():
    assert score_garment(unknown_evidence, context, request).score == 0
    assert not score_garment(unknown_evidence, context, request).reasons


def test_absolute_exclusion_removes_only_verified_conflicts():
    assert score_garment(leather_evidence, exclude_leather, request).excluded
    unknown = score_garment(unknown_evidence, exclude_leather, request)
    assert not unknown.excluded
    # the panel can say leather was not verified
    assert unknown.unverified == ("Leather",)


def test_a_verified_absence_request_excludes_unknown_evidence():
    assert score_garment(unknown_evidence, exclude_leather, verified_request).excluded


def test_a_known_material_without_the_excluded_one_is_verified_absence():
    cotton = evidence_for("Jacket", Material="100% Cotton")
    match = score_garment(cotton, exclude_leather, verified_request)
    assert not match.excluded and match.unverified == ()


def test_a_request_exclusion_applies_without_a_profile():
    asked = GarmentRequest(
        description="jacket",
        exclusions=(ClothingKey(category="material", value="leather"),),
    )
    assert score_garment(leather_evidence, _context(), asked).excluded


def test_faux_leather_is_not_leather():
    for title in (
        "Faux leather biker jacket",
        "Vegan leather jacket",
        "Leather-look jacket",
        "Leatherette jacket",
    ):
        evidence = evidence_for(title)
        assert "leather" not in evidence.values.get("material", frozenset()), title
        assert not score_garment(evidence, exclude_leather, request).excluded


def test_lace_up_boots_are_not_lace():
    assert "lace" not in evidence_for("Lace-up ankle boots").values.get(
        "material", frozenset()
    )
    assert "lace" in evidence_for("Floral lace dress").values["material"]


def test_a_structured_variant_overrides_its_title():
    evidence = evidence_for("Leather jacket", Material="Cotton", Color="Navy")
    assert evidence.values["material"] == frozenset({"cotton"})
    assert "material" in evidence.known
    assert "colour" in evidence.known
    title_only = evidence_for("Leather jacket")
    assert "material" not in title_only.known


def test_a_variant_colour_overrides_the_title_colour():
    evidence = evidence_for("Black jacket", Color="Burgundy")
    assert "burgundy" in evidence.values["colour"]
    assert "black" not in evidence.values["colour"]


def test_the_seller_is_never_the_brand():
    evidence = evidence_for("Jacket")
    assert not evidence.values.get("brand")
    lover = _context(_direct("brand", "Leather Lane Boutique"))
    assert score_garment(evidence, lover, request).score == 0


def test_direct_like_and_avoid_weigh_eight_points():
    assert score_garment(leather_evidence, context, request).score == 8
    avoid = _context(_direct("material", "leather", "avoid"))
    assert score_garment(leather_evidence, avoid, request).score == -8


def test_quiz_likes_weigh_four_and_a_direct_decision_wins():
    quiz = _context(_quiz("material", "leather"))
    assert score_garment(leather_evidence, quiz, request).score == 4
    conflicting = _context(
        _quiz("material", "leather"), _direct("material", "leather", "avoid")
    )
    assert score_garment(leather_evidence, conflicting, request).score == -8
    conflicting = _context(
        _quiz("material", "leather", "avoid"), _direct("material", "leather")
    )
    assert score_garment(leather_evidence, conflicting, request).score == 8


def test_each_characteristic_counts_once():
    twice = _context(_direct("material", "leather"), _direct("material", "Leather"))
    assert score_garment(leather_evidence, twice, request).score == 8


def test_colour_groups_reuse_the_shade_registry():
    dark = _context(_quiz("colour", "black-and-dark"))
    assert score_garment(leather_evidence, dark, request).score == 4
    match = score_garment(leather_evidence, dark, request)
    assert match.reasons == ("Black and dark tones",)
    named = _context(_direct("colour", "burgundy"))
    assert (
        score_garment(evidence_for("Jacket", Color="Burgundy"), named, request).score
        == 8
    )


def test_archetype_contribution_is_normalized_and_capped():
    studded = evidence_for("Studded jacket")
    one = _context(affinities=(Affinity(archetype="dramatic", percent=50.0),))
    assert score_garment(studded, one, request).score == 1.5
    full = _context(
        affinities=(
            Affinity(archetype="dramatic", percent=100.0),
            Affinity(archetype="magnetic", percent=100.0),
        )
    )
    both = evidence_for("Studded sheer fitted top")
    assert score_garment(both, full, request).score == 3


def test_reasons_come_only_from_matched_evidence():
    match = score_garment(
        evidence_for("Black leather jacket"), dramatic_leather_context, request
    )
    assert match.reasons == ("Leather",)
    studded = score_garment(
        evidence_for("Studded leather jacket"), dramatic_leather_context, request
    )
    assert studded.reasons == ("Leather", "Dramatic style")


def test_no_profile_scores_zero():
    assert score_garment(leather_evidence, _context(), request) == StyleMatch(
        score=0, reasons=(), unverified=(), excluded=False
    )


def test_silhouette_from_a_fit_option_and_from_the_title():
    fitted = evidence_for("Top", Fit="Relaxed")
    assert fitted.values["silhouette"] == frozenset({"sporty"})
    assert "silhouette" in fitted.known
    assert "classic" in evidence_for("Tailored blazer").values["silhouette"]


def test_free_text_values_match_whole_words_only():
    cord = _context(_direct("material", "corduroy"))
    assert score_garment(evidence_for("Corduroy trousers"), cord, request).score == 8
    assert score_garment(evidence_for("Cordless trousers"), cord, request).score == 0


def test_query_terms_blend_at_most_two_compatible_likes():
    prefs = _context(
        _direct("material", "leather"),
        _quiz("aesthetic", "minimalist"),
        _quiz("silhouette", "classic"),
        _direct("colour", "black-and-dark"),
    )
    assert query_terms("jacket", prefs) == ("leather", "minimalist")
    # a query that already names a material keeps it
    assert query_terms("linen shirt", prefs) == ("minimalist", "tailored")
    assert query_terms("jacket", _context(mode="exact")) == ()
    exact = prefs.model_copy(update={"mode": "exact"})
    assert query_terms("jacket", exact) == ()


def test_avoided_likes_are_not_blended():
    prefs = _context(
        _quiz("material", "leather"), _direct("material", "leather", "avoid")
    )
    assert query_terms("jacket", prefs) == ()


def test_the_rank_context_round_trips_as_json():
    again = GarmentRankContext.model_validate_json(
        dramatic_leather_context.model_dump_json()
    )
    assert again == dramatic_leather_context


def test_negated_materials_are_not_the_material():
    liked = _context(_direct("material", "leather"))
    for title in (
        "Leather-free jacket",
        "Non leather jacket",
        "Non-leather jacket",
        "No leather jacket",
        "Jacket without leather",
        "Jacket, not leather",
    ):
        evidence = evidence_for(title)
        assert "leather" not in evidence.values.get("material", frozenset()), title
        assert not score_garment(evidence, exclude_leather, request).excluded, title
        match = score_garment(evidence, liked, request)
        assert match.score == 0 and match.reasons == (), title
    # the existing guards still hold, and genuine leather still counts
    assert score_garment(evidence_for("Faux leather jacket"), liked, request).score == 0
    assert score_garment(evidence_for("Leather jacket"), liked, request).score == 8


def test_query_terms_never_blend_what_the_request_excludes():
    liked = _context(_direct("material", "leather"), _quiz("aesthetic", "gothic"))
    excluding = GarmentRequest(
        description="jacket",
        exclusions=(ClothingKey(category="material", value="Leather"),),
    )
    assert query_terms("jacket", liked, excluding) == ("gothic",)
    assert query_terms("jacket", liked, request) == ("leather", "gothic")
