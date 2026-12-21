import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.fragrance_advisor import (
    FragranceAdvisor,
    FragranceRequest,
)
from coolhunter_api.domain.fragrance import (
    Alternative,
    FragranceComparison,
    FragranceLookup,
    FragrancePage,
    FragranceProfile,
    FragranceRef,
    is_provider_id,
)
from coolhunter_api.domain.fragrance_quiz import (
    Favorite,
    FragranceAnswers,
    derive_affinities,
)
from coolhunter_api.domain.profile import (
    FragranceFact,
    Profile,
    ScentNote,
    ScentsFact,
)
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)

NOW = datetime(2026, 12, 1, tzinfo=UTC)


class Clock:
    def now(self):
        return NOW


def perfume(id, accords=("citrus",), house="House", name=None, **changes):
    return FragranceProfile(
        id=id, house=house, name=name or id, accords=accords, **changes
    )


def page(*items, generic=False, relaxed=False):
    return FragrancePage(
        items=items,
        next_cursor=None,
        total=len(items),
        generic=generic,
        relaxed=relaxed,
    )


class FakeDiscovery:
    """A scripted provider: every call is recorded; nothing goes on the network."""

    def __init__(self, *, pages=None, lookups=None, alternatives=(), compared=()):
        self.calls: list[tuple[str, object]] = []
        self.pages = pages or {}
        self.lookups = lookups or {}
        self.alternative_items = alternatives
        self.compared = compared
        self.fail: dict[str, Exception] = {}

    def _record(self, method, payload):
        self.calls.append((method, payload))
        if method in self.fail:
            raise self.fail[method]

    @staticmethod
    def _limit(values, most, longest=120):
        # the real adapter rejects, never trims
        if len(values) > most or any(len(v) > longest for v in values):
            raise FragranceQueryRejected()

    async def recommend(self, **kwargs):
        self._record("recommend", kwargs)
        self._limit(kwargs.get("likes", ()), 6)
        self._limit(kwargs.get("dislikes", ()), 6)
        self._limit(kwargs.get("liked_notes", ()), 8, 60)
        self._limit(kwargs.get("avoided_notes", ()), 8, 60)
        return self.pages.get("recommend", page())

    async def search(self, **kwargs):
        self._record("search", kwargs)
        self._limit(kwargs.get("notes_include", ()), 8, 60)
        self._limit(kwargs.get("notes_exclude", ()), 8, 60)
        return self.pages.get("search", page())

    async def similar(self, provider_id, **kwargs):
        self._record("similar", {"provider_id": provider_id, **kwargs})
        return self.pages.get("similar", page())

    async def alternatives(self, provider_id, **kwargs):
        self._record("alternatives", {"provider_id": provider_id, **kwargs})
        return self.alternative_items

    async def get(self, ref):
        self._record("get", ref)
        key = ref.provider_id or ref.name
        answer = self.lookups.get(key)
        if isinstance(answer, Exception):
            raise answer
        return answer or FragranceLookup(status="not_found", profile=None)

    async def compare(self, provider_ids):
        self.calls.append(("compare", tuple(provider_ids)))
        if "compare" in self.fail:
            raise self.fail["compare"]
        perfumes = tuple(p for p in self.compared if p.id in provider_ids)
        if sorted(p.id for p in perfumes) != sorted(provider_ids):
            # as the real adapter: the provider resolved something else
            raise FragranceNotInIndex()
        return FragranceComparison(
            perfumes=perfumes,
            shared_notes=(),
            unique_notes={},
            shared_accords=(),
            differences=(),
            closeness=None,
        )

    def methods(self):
        return [method for method, _ in self.calls]


def found(profile, status="found"):
    return FragranceLookup(status=status, profile=profile)


def quiz_profile(**changes):
    answers = FragranceAnswers(
        **(
            {
                "version": 1,
                "favourites": (),
                "notes": ("citrus",),
                "moods": ("unsure",),
                "impressions": ("unsure",),
                "occasions": ("unsure",),
                "projection": "unsure",
                "avoids": (),
            }
            | changes
        )
    )
    return Profile(
        fragrance=FragranceFact(
            version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
        )
    )


def scents_profile(liked=(), avoided=()):
    return Profile(
        scents=ScentsFact(
            liked=tuple(ScentNote(note=n) for n in liked),
            avoided=tuple(ScentNote(note=n) for n in avoided),
            confirmed_at=NOW,
        )
    )


def advise(fake, request, profile=None):
    advisor = FragranceAdvisor(fake, Clock())
    return asyncio.run(advisor.advise(request, profile or Profile()))


def inspect(fake, refs, compare=False, profile=None):
    advisor = FragranceAdvisor(fake, Clock())
    return asyncio.run(advisor.inspect(refs, compare, profile or Profile()))


# --- recommend ----------------------------------------------------------------


def test_recommend_merges_the_stated_taste_with_the_request_notes():
    fake = FakeDiscovery(
        pages={
            "recommend": page(
                perfume("oudy", ("vanilla", "oud")),
                perfume("plain", ("citrus",)),
                perfume("sweet", ("vanilla", "amber"), projection=4),
            )
        }
    )
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", liked_notes=("Amber",), occasion="evening"),
        scents_profile(liked=("vanilla",), avoided=("oud",)),
    )
    (method, sent), *_ = fake.calls
    assert method == "recommend"
    assert sent["liked_notes"] == ["amber", "vanilla"]
    assert sent["avoided_notes"] == ["oud"]
    assert sent["occasion"] == "evening"
    assert answer.status == "results"
    assert [i.profile.id for i in answer.items] == ["sweet", "plain"]
    assert answer.items[0].reasons == ("Has amber and vanilla, which you like.",)
    assert answer.items[0].projection_label == "Prominent"
    assert "the scents you told us" in answer.taste_used
    assert "this request's notes" in answer.taste_used


def test_recommend_sends_quiz_favourites_as_ids_and_resolves_them_for_ranking():
    favourite = perfume("fav-1", ("cedar",))
    fake = FakeDiscovery(
        pages={"recommend": page(favourite, perfume("pick", ("cedar",)))},
        lookups={"fav-1": found(favourite)},
    )
    profile = quiz_profile(favourites=(Favorite(provider_id="fav-1", label="Fav"),))
    answer = advise(fake, FragranceRequest(mode="recommend"), profile)
    assert fake.methods() == ["get", "recommend"]
    assert fake.calls[0][1] == FragranceRef(provider_id="fav-1")
    assert fake.calls[1][1]["likes"] == ["fav-1"]
    # the favourite itself is never recommended back
    assert [i.profile.id for i in answer.items] == ["pick"]
    assert answer.items[0].reasons[0] == "Shares cedar with one of your favourites."
    assert "your fragrance quiz" in answer.taste_used


def test_the_call_budget_drops_the_favourites_that_do_not_fit():
    favourites = tuple(
        Favorite(provider_id=None, label=label) for label in ("One", "Two", "Three")
    )
    fake = FakeDiscovery(
        pages={"recommend": page(perfume("pick"))},
        lookups={
            name: found(perfume(name.casefold())) for name in ("One", "Two", "Three")
        },
    )
    answer = advise(
        fake, FragranceRequest(mode="recommend"), quiz_profile(favourites=favourites)
    )
    assert fake.methods() == ["get", "get", "recommend"]
    assert fake.calls[-1][1]["likes"] == ["one", "two"]
    assert "2 of your favourites" in answer.taste_used
    assert "1 favourite left out: call limit" in answer.taste_used


def test_a_favourite_name_is_never_guessed():
    favourites = (Favorite(provider_id=None, label="Sauvage"),)
    fake = FakeDiscovery(
        pages={"recommend": page(perfume("pick"))},
        lookups={
            "Sauvage": found(
                perfume("sauvage-edp", name="Sauvage Eau de Parfum"),
                status="assumed_concentration",
            )
        },
    )
    answer = advise(
        fake, FragranceRequest(mode="recommend"), quiz_profile(favourites=favourites)
    )
    assert fake.calls[-1][1]["likes"] == []
    assert "1 favourite not matched" in answer.taste_used


def test_a_named_fragrance_in_the_request_is_a_like_for_that_search_only():
    named = perfume("named-id", ("cedar",), name="Named")
    fake = FakeDiscovery(
        pages={"recommend": page(named, perfume("pick", ("cedar",)))},
        lookups={"Named": found(named)},
    )
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", like=FragranceRef(name="Named")),
        scents_profile(liked=("cedar",)),
    )
    assert fake.calls[-1][1]["likes"] == ["named-id"]
    assert [i.profile.id for i in answer.items] == ["pick"]
    assert "the fragrance you named" in answer.taste_used


def test_generic_and_relaxed_picks_are_flagged():
    fake = FakeDiscovery(
        pages={"recommend": page(perfume("a"), generic=True, relaxed=True)}
    )
    answer = advise(fake, FragranceRequest(mode="recommend", liked_notes=("zzz",)))
    assert answer.generic is True
    assert answer.relaxed is True


def test_quiz_avoids_reach_the_provider_within_its_limit_and_are_enforced_locally():
    fake = FakeDiscovery(
        pages={
            "recommend": page(
                perfume("smoky", ("citrus", "rum")),
                perfume("clean", ("citrus",)),
            )
        }
    )
    profile = quiz_profile(avoids=("smoke", "sweet", "fruit"))
    answer = advise(
        fake, FragranceRequest(mode="recommend", avoided_notes=("Oud",)), profile
    )
    sent = fake.calls[-1][1]["avoided_notes"]
    assert len(sent) == 8
    assert sent[:4] == ["oud", "smoky", "sweet", "fruit"]
    # "rum" was not sent, yet the provider's pick carrying it is dropped
    assert "rum" not in sent
    assert [i.profile.id for i in answer.items] == ["clean"]


def test_too_many_stated_avoided_notes_are_rejected_before_any_call():
    profile = scents_profile(avoided=tuple(f"note {i}" for i in range(8)))
    fake = FakeDiscovery()
    with pytest.raises(FragranceQueryRejected) as raised:
        advise(
            fake,
            FragranceRequest(mode="recommend", avoided_notes=("oud",)),
            profile,
        )
    assert fake.calls == []
    assert "oud" not in str(raised.value)


# --- search ---------------------------------------------------------------------


def test_search_sends_the_request_notes_and_ranks_with_the_taste():
    fake = FakeDiscovery(
        pages={
            "search": page(
                perfume("a", ("citrus",)),
                perfume("b", ("vanilla", "citrus")),
            )
        }
    )
    answer = advise(
        fake,
        FragranceRequest(
            mode="search",
            description="a summer scent",
            liked_notes=("citrus",),
            season="summer",
            audience="unisex",
        ),
        scents_profile(liked=("vanilla",), avoided=("oud",)),
    )
    (method, sent), *_ = fake.calls
    assert method == "search"
    assert sent["query"] == "a summer scent"
    assert sent["notes_include"] == ["citrus"]
    assert sent["notes_exclude"] == ["oud"]
    assert sent["season"] == "summer"
    assert sent["gender"] == "unisex"
    assert [i.profile.id for i in answer.items] == ["b", "a"]


# --- similar and alternatives ---------------------------------------------------


def test_similar_keeps_the_provider_order_and_drops_avoided_and_the_seed():
    seed = perfume("seed", ("cedar", "vetiver"), name="Seed")
    fake = FakeDiscovery(
        pages={
            "similar": page(
                perfume("z", ("cedar",)),
                seed,
                perfume("oudy", ("oud",)),
                perfume("a", ("vetiver", "citrus")),
            )
        },
        lookups={"Seed": found(seed)},
    )
    answer = advise(
        fake,
        FragranceRequest(
            mode="similar", like=FragranceRef(name="Seed"), steer="fresher"
        ),
        scents_profile(avoided=("oud",)),
    )
    assert fake.methods() == ["get", "similar"]
    assert fake.calls[1][1]["provider_id"] == "seed"
    assert fake.calls[1][1]["steer"] == "fresher"
    assert [i.profile.id for i in answer.items] == ["z", "a"]
    assert answer.items[0].reasons == ("Shares cedar with Seed.",)


def test_similar_with_a_provider_id_needs_no_lookup():
    fake = FakeDiscovery(pages={"similar": page(perfume("a"))})
    advise(
        fake,
        FragranceRequest(mode="similar", like=FragranceRef(provider_id="seed")),
    )
    assert fake.methods() == ["similar"]


def test_alternatives_keep_the_provider_order_with_verified_profiles():
    seed = perfume("seed", ("cedar",), name="Seed")
    alts = tuple(
        Alternative(
            profile_id=id, name=id, house="House", closeness="very close", why="x"
        )
        for id in ("z", "oudy", "a")
    )
    fake = FakeDiscovery(
        lookups={"Seed": found(seed)},
        alternatives=alts,
        compared=(
            seed,
            perfume("a", ("cedar",)),
            perfume("oudy", ("oud",)),
            perfume("z", ("citrus",)),
        ),
    )
    answer = advise(
        fake,
        FragranceRequest(mode="alternatives", like=FragranceRef(name="Seed")),
        scents_profile(avoided=("oud",)),
    )
    assert fake.methods() == ["get", "alternatives", "compare"]
    assert fake.calls[2][1] == ("seed", "z", "oudy", "a")
    assert [i.profile.id for i in answer.items] == ["z", "a"]
    # the provider's own "why" is never passed on
    assert all("x" not in r for i in answer.items for r in i.reasons)


# --- statuses -------------------------------------------------------------------


def test_a_named_fragrance_outside_the_index_is_not_in_index():
    fake = FakeDiscovery(lookups={"Chanel No 5": FragranceNotInIndex()})
    answer = advise(
        fake,
        FragranceRequest(mode="similar", like=FragranceRef(name="Chanel No 5")),
    )
    assert answer.status == "not_in_index"
    assert answer.items == ()
    assert fake.methods() == ["get"]


def test_a_lookup_that_finds_nothing_is_not_in_index():
    answer = advise(
        FakeDiscovery(),
        FragranceRequest(mode="similar", like=FragranceRef(name="Nothing")),
    )
    assert answer.status == "not_in_index"


def test_another_version_is_offered_never_used_as_the_seed():
    other = perfume("edt", name="Named Eau de Toilette")
    fake = FakeDiscovery(lookups={"Named": found(other, status="other_version")})
    answer = advise(
        fake,
        FragranceRequest(
            mode="similar", like=FragranceRef(name="Named", concentration="EDP")
        ),
    )
    assert answer.status == "other_version"
    assert [i.profile.id for i in answer.items] == ["edt"]
    assert fake.methods() == ["get"]


def test_an_outage_is_unavailable():
    fake = FakeDiscovery()
    fake.fail["recommend"] = FragranceCatalogUnavailable()
    answer = advise(
        fake, FragranceRequest(mode="recommend"), scents_profile(liked=("rose",))
    )
    assert answer.status == "unavailable"
    assert answer.items == ()


def test_not_in_index_from_the_main_call_is_not_an_outage():
    fake = FakeDiscovery()
    fake.fail["search"] = FragranceNotInIndex()
    answer = advise(
        fake,
        FragranceRequest(mode="search", description="by some house"),
        scents_profile(liked=("rose",)),
    )
    assert answer.status == "not_in_index"


def test_fragrance_free_suppresses_discovery_without_calling():
    fake = FakeDiscovery()
    profile = quiz_profile(notes=("unsure",), avoids=("no-fragrance",))
    for mode in ("recommend", "search"):
        answer = advise(
            fake, FragranceRequest(mode=mode, liked_notes=("rose",)), profile
        )
        assert answer.status == "fragrance_free"
    answer = advise(
        fake,
        FragranceRequest(mode="similar", like=FragranceRef(provider_id="x")),
        profile,
    )
    assert answer.status == "fragrance_free"
    assert fake.calls == []


# --- scope "other" ----------------------------------------------------------------


def test_a_gift_search_ignores_the_saved_taste():
    fake = FakeDiscovery(
        pages={"recommend": page(perfume("oudy", ("oud",)), perfume("b"))}
    )
    profile = scents_profile(liked=("vanilla",), avoided=("oud",))
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", liked_notes=("rose",), scope="other"),
        profile,
    )
    sent = fake.calls[0][1]
    assert sent["liked_notes"] == ["rose"]
    assert sent["avoided_notes"] == []
    assert sent["likes"] == []
    assert {i.profile.id for i in answer.items} == {"oudy", "b"}
    assert "the scents you told us" not in answer.taste_used


def test_a_gift_for_someone_ignores_the_shoppers_fragrance_free_answer():
    fake = FakeDiscovery(pages={"recommend": page(perfume("b"))})
    profile = quiz_profile(notes=("unsure",), avoids=("no-fragrance",))
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", liked_notes=("rose",), scope="other"),
        profile,
    )
    assert answer.status == "results"


# --- cold start -------------------------------------------------------------------


def test_no_data_asks_about_scents_first_without_calling():
    fake = FakeDiscovery()
    answer = advise(fake, FragranceRequest(mode="recommend"))
    assert answer.status == "needs_question"
    assert answer.question == "scents"
    assert fake.calls == []


def test_after_the_scents_question_is_declined_it_asks_the_occasion():
    answer = advise(FakeDiscovery(), FragranceRequest(mode="search", asked=("scents",)))
    assert answer.question == "occasion"


def test_after_both_questions_it_searches_with_what_it_has():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a"), generic=True)})
    answer = advise(
        fake,
        FragranceRequest(
            mode="recommend", asked=("scents", "occasion"), occasion="office"
        ),
    )
    assert answer.status == "results"
    assert answer.generic is True


def test_an_occasion_already_given_skips_that_question():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a"))})
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", asked=("scents",), occasion="evening"),
    )
    assert answer.status == "results"


def test_a_request_that_carries_notes_asks_nothing():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a"))})
    answer = advise(fake, FragranceRequest(mode="recommend", liked_notes=("rose",)))
    assert answer.status == "results"
    assert answer.question is None


def test_a_saved_taste_asks_nothing():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a"))})
    answer = advise(
        fake, FragranceRequest(mode="recommend"), scents_profile(liked=("rose",))
    )
    assert answer.status == "results"


# --- inspect ----------------------------------------------------------------------


def test_inspect_looks_up_and_explains_a_conflict_with_the_taste():
    named = perfume("n", ("oud", "rose"), name="Named", projection=1)
    fake = FakeDiscovery(lookups={"Named": found(named)})
    inspection = inspect(
        fake,
        [FragranceRef(name="Named")],
        profile=scents_profile(avoided=("oud",)),
    )
    (item,) = inspection.items
    assert inspection.status == "results"
    assert item.status == "found"
    assert item.profile == named
    assert item.projection_label == "Close to skin"
    assert item.conflicts == ("Has oud, which you avoid.",)


def test_inspect_works_for_a_fragrance_free_shopper():
    named = perfume("n", name="Named")
    fake = FakeDiscovery(lookups={"Named": found(named)})
    profile = quiz_profile(notes=("unsure",), avoids=("no-fragrance",))
    inspection = inspect(fake, [FragranceRef(name="Named")], profile=profile)
    assert inspection.items[0].status == "found"


def test_compare_resolves_names_first_and_never_compares_a_substitute():
    exact = perfume("exact", name="Exact")
    other = perfume("other-edt", name="Other Eau de Toilette")
    fake = FakeDiscovery(
        lookups={
            "Exact": found(exact),
            "Other": found(other, status="other_version"),
        },
        compared=(exact, perfume("by-id")),
    )
    inspection = inspect(
        fake,
        [
            FragranceRef(name="Exact"),
            FragranceRef(name="Other", concentration="EDP"),
            FragranceRef(provider_id="by-id"),
        ],
        compare=True,
    )
    assert fake.methods() == ["get", "get", "compare"]
    assert fake.calls[-1][1] == ("exact", "by-id")
    assert [i.status for i in inspection.items] == ["found", "other_version", "found"]
    assert inspection.comparison is not None


def test_compare_respects_the_call_budget():
    fake = FakeDiscovery(
        lookups={n: found(perfume(n.casefold(), name=n)) for n in ("A", "B", "C")},
        compared=(perfume("a"), perfume("b")),
    )
    inspection = inspect(
        fake, [FragranceRef(name=n) for n in ("A", "B", "C")], compare=True
    )
    assert fake.methods() == ["get", "get", "compare"]
    assert [i.status for i in inspection.items] == ["found", "found", "not_looked_up"]


def test_compare_needs_two_comparable_fragrances():
    fake = FakeDiscovery(lookups={"A": found(perfume("a", name="A"))})
    inspection = inspect(
        fake, [FragranceRef(name="A"), FragranceRef(name="Missing")], compare=True
    )
    assert fake.methods() == ["get", "get"]
    assert inspection.comparison is None
    assert [i.status for i in inspection.items] == ["found", "not_in_index"]


def test_inspect_outage_is_unavailable():
    fake = FakeDiscovery(lookups={"A": FragranceCatalogUnavailable()})
    inspection = inspect(fake, [FragranceRef(name="A")])
    assert inspection.status == "unavailable"


# --- review fixes -------------------------------------------------------------------


def _alternatives(*ids):
    return tuple(
        Alternative(
            profile_id=id, name=id, house="House", closeness="very close", why="x"
        )
        for id in ids
    )


@pytest.mark.parametrize(
    "error", [FragranceNotInIndex(), FragranceCatalogUnavailable()]
)
def test_a_failed_compare_falls_back_to_the_bare_alternatives(error):
    fake = FakeDiscovery(alternatives=_alternatives("a", "b"))
    fake.fail["compare"] = error
    answer = advise(
        fake,
        FragranceRequest(mode="alternatives", like=FragranceRef(provider_id="seed")),
    )
    assert fake.methods() == ["alternatives", "compare"]
    assert answer.status == "results"
    assert [i.profile.id for i in answer.items] == ["a", "b"]
    assert all(i.reasons == () for i in answer.items)


def test_bare_alternatives_are_dropped_when_avoided_notes_are_set():
    # the fake's compare returns fewer ids than asked: the real adapter's not-in-index
    fake = FakeDiscovery(
        alternatives=_alternatives("a", "b"), compared=(perfume("a", ("cedar",)),)
    )
    answer = advise(
        fake,
        FragranceRequest(mode="alternatives", like=FragranceRef(provider_id="seed")),
        scents_profile(avoided=("oud",)),
    )
    assert answer.status == "results"
    assert answer.items == ()


def test_compare_runs_on_bare_names_and_flags_the_assumed_concentration():
    fake = FakeDiscovery(
        lookups={
            "A": found(perfume("a", name="A EDP"), status="assumed_concentration"),
            "B": found(perfume("b", name="B EDT"), status="assumed_concentration"),
        },
        compared=(perfume("a", name="A EDP"), perfume("b", name="B EDT")),
    )
    inspection = inspect(
        fake, [FragranceRef(name="A"), FragranceRef(name="B")], compare=True
    )
    assert fake.methods() == ["get", "get", "compare"]
    assert inspection.comparison is not None
    assert [i.status for i in inspection.items] == [
        "assumed_concentration",
        "assumed_concentration",
    ]
    assert all(i.in_comparison for i in inspection.items)


def test_another_version_is_never_compared_and_says_so():
    fake = FakeDiscovery(
        lookups={
            "A": found(perfume("a", name="A")),
            "B": found(perfume("b-edt", name="B EDT"), status="other_version"),
            "C": found(perfume("c", name="C"), status="assumed_concentration"),
        },
        compared=(perfume("a"), perfume("c")),
    )
    fake_refs = [FragranceRef(name="A"), FragranceRef(name="B", concentration="EDP")]
    inspection = inspect(fake, [*fake_refs, FragranceRef(provider_id="c")], True)
    assert fake.calls[-1] == ("compare", ("a", "c"))
    statuses = [(i.status, i.in_comparison) for i in inspection.items]
    assert statuses == [("found", True), ("other_version", False), ("found", True)]


def test_a_ref_by_id_is_looked_up_when_no_comparison_runs():
    fake = FakeDiscovery(lookups={"p1": found(perfume("p1"))})
    inspection = inspect(
        fake,
        [FragranceRef(provider_id="p1"), FragranceRef(name="Missing")],
        compare=True,
    )
    assert fake.methods() == ["get", "get"]
    assert [i.status for i in inspection.items] == ["found", "not_in_index"]
    assert inspection.comparison is None


@pytest.mark.parametrize(
    "lookup",
    [None, FragranceNotInIndex(), FragranceQueryRejected()],
)
def test_a_stale_favourite_id_is_dropped_from_the_likes(lookup):
    fake = FakeDiscovery(
        pages={"recommend": page(perfume("pick"))},
        lookups={} if lookup is None else {"stale": lookup},
    )
    profile = quiz_profile(favourites=(Favorite(provider_id="stale", label="Gone"),))
    answer = advise(fake, FragranceRequest(mode="recommend"), profile)
    assert answer.status == "results"
    assert fake.calls[-1][1]["likes"] == []
    assert "1 favourite not matched" in answer.taste_used
    assert not any("of your favourites" in u for u in answer.taste_used)


def test_quiz_favourite_ids_follow_the_provider_id_format():
    # the quiz's own pattern and the port's agree, so a saved id is never refused as one
    assert is_provider_id("abc_DEF-123")
    assert not is_provider_id("has space")
    with pytest.raises(ValueError):
        Favorite(provider_id="has space", label="x")


def test_a_favourite_saved_by_name_and_skipped_for_budget_is_never_offered_back():
    favourites = tuple(
        Favorite(provider_id=None, label=label) for label in ("One", "Two", "Three")
    )
    fake = FakeDiscovery(
        pages={
            "recommend": page(
                perfume("three-edp", name="Three Eau de Parfum"), perfume("x")
            )
        },
        lookups={n: found(perfume(n.casefold(), name=n)) for n in ("One", "Two")},
    )
    answer = advise(
        fake, FragranceRequest(mode="recommend"), quiz_profile(favourites=favourites)
    )
    assert [i.profile.id for i in answer.items] == ["x"]


def test_a_gift_search_still_sends_and_enforces_its_own_avoids():
    fake = FakeDiscovery(
        pages={"search": page(perfume("oudy", ("oud",)), perfume("b", ("rose",)))}
    )
    answer = advise(
        fake,
        FragranceRequest(
            mode="search", liked_notes=("rose",), avoided_notes=("oud",), scope="other"
        ),
        scents_profile(avoided=("vanilla",)),
    )
    assert fake.calls[0][1]["notes_exclude"] == ["oud"]
    assert [i.profile.id for i in answer.items] == ["b"]


def test_nothing_matched_flags_picks_without_evidence_for_the_taste():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a", ("citrus",)))})
    answer = advise(
        fake, FragranceRequest(mode="recommend"), scents_profile(liked=("vanilla",))
    )
    assert answer.nothing_matched is True

    fake = FakeDiscovery(pages={"recommend": page(perfume("a", ("vanilla",)))})
    answer = advise(
        fake, FragranceRequest(mode="recommend"), scents_profile(liked=("vanilla",))
    )
    assert answer.nothing_matched is False


def test_nothing_matched_needs_a_taste_and_some_picks():
    fake = FakeDiscovery(pages={"recommend": page(perfume("a"))})
    answer = advise(
        fake,
        FragranceRequest(mode="recommend", asked=("scents", "occasion")),
    )
    assert answer.nothing_matched is False
    empty = advise(
        FakeDiscovery(), FragranceRequest(mode="recommend", liked_notes=("rose",))
    )
    assert empty.nothing_matched is False


# --- the turn's call budget, shared across requests -----------------------------


def test_a_shared_budget_caps_the_provider_calls_across_requests():
    from coolhunter_api.application.fragrance_advisor import (
        CallBudget,
        CallBudgetSpent,
    )

    fake = FakeDiscovery(
        pages={"similar": page(perfume("near"))},
        lookups={"Seed": found(perfume("seed"))},
    )
    advisor = FragranceAdvisor(fake, Clock())
    budget = CallBudget()
    similar = FragranceRequest(mode="similar", like=FragranceRef(name="Seed"))
    asyncio.run(advisor.advise(similar, Profile(), budget))
    assert budget.left == 1
    # a second similar needs a lookup and a search: refused before any call
    with pytest.raises(CallBudgetSpent):
        asyncio.run(advisor.advise(similar, Profile(), budget))
    assert len(fake.calls) == 2
    recommend = FragranceRequest(mode="recommend", liked_notes=("rose",))
    asyncio.run(advisor.advise(recommend, Profile(), budget))
    assert budget.left == 0 and len(fake.calls) == 3
    with pytest.raises(CallBudgetSpent):
        asyncio.run(
            advisor.inspect([FragranceRef(name="Seed")], False, Profile(), budget)
        )
    assert len(fake.calls) == 3


def test_answers_that_need_no_provider_call_come_with_no_budget_left():
    from coolhunter_api.application.fragrance_advisor import CallBudget

    fake = FakeDiscovery()
    budget = CallBudget(left=0)
    advisor = FragranceAdvisor(fake, Clock())
    answer = asyncio.run(
        advisor.advise(FragranceRequest(mode="recommend"), Profile(), budget)
    )
    assert answer.status == "needs_question"
    assert fake.calls == []


def test_alternatives_with_one_call_left_skip_the_compare():
    from coolhunter_api.application.fragrance_advisor import CallBudget

    fake = FakeDiscovery(
        alternatives=(
            Alternative(
                profile_id="alt", name="Alt", house="H", closeness="c", why="w"
            ),
        )
    )
    request = FragranceRequest(
        mode="alternatives", like=FragranceRef(provider_id="seed")
    )
    answer = asyncio.run(
        FragranceAdvisor(fake, Clock()).advise(request, Profile(), CallBudget(left=1))
    )
    assert fake.methods() == ["alternatives"]
    assert [i.profile.id for i in answer.items] == ["alt"]


def test_similar_without_a_fragrance_raises_its_own_error():
    from coolhunter_api.application.fragrance_advisor import NeedsAFragrance

    with pytest.raises(NeedsAFragrance):
        advise(FakeDiscovery(), FragranceRequest(mode="similar"))
