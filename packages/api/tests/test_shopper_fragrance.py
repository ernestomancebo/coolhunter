"""The shopper's fragrance tools: behind their flag, compact, and under the cap.

A scripted chat model plays the model and a scripted port plays 10ML, so nothing
here calls either.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from coolhunter_api.application.agent_context import fragrance_context
from coolhunter_api.application.fragrance_advisor import FragranceAdvisor
from coolhunter_api.domain.fragrance import (
    FragranceLookup,
    FragrancePage,
    FragranceProfile,
    NotePyramid,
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
from coolhunter_api.infrastructure.shopper_agent import (
    GIFT_SCOPE_SAY,
    TOOL_DESCRIPTIONS,
    LangGraphShopperAgent,
)
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)
from coolhunter_api.testing import (
    NOW,
    USER,
    FakeClock,
    FakeFragranceDiscovery,
    InMemoryHuntStore,
    InMemoryProfileStore,
)
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

FRAGRANCE_TOOLS = ("find_fragrances", "inspect_fragrances", "save_scents")


class Scripted(GenericFakeChatModel):
    seen: list[list] = Field(default_factory=list)
    bound: list[list[str]] = Field(default_factory=list)

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        return self._generate(messages, stop=stop, **kwargs)

    def bind_tools(self, tools, **kwargs):
        self.bound.append([tool.name for tool in tools])
        return self


def asked(*steps) -> Scripted:
    def message(i, step):
        if isinstance(step, str):
            return AIMessage(step)
        calls = step if isinstance(step, list) else [step]
        return AIMessage(
            "",
            tool_calls=[
                {"name": name, "args": args, "id": f"c{i}-{j}", "type": "tool_call"}
                for j, (name, args) in enumerate(calls)
            ],
        )

    return Scripted(messages=iter([message(i, s) for i, s in enumerate(steps)]))


@pytest.fixture
def stores():
    return SimpleNamespace(
        profiles=InMemoryProfileStore(),
        hunts=InMemoryHuntStore(),
        discovery=FakeFragranceDiscovery(),
    )


@pytest.fixture
def build(stores):
    def make(model, *, fragrance=True, saver=None, **kwargs):
        advisor = (
            FragranceAdvisor(stores.discovery, FakeClock(NOW)) if fragrance else None
        )
        return LangGraphShopperAgent(
            chat=lambda: model,
            profiles=stores.profiles,
            hunts=stores.hunts,
            clock=FakeClock(NOW),
            checkpointer=saver or InMemorySaver(),
            prompt="You are a test shopper.",
            fragrance=advisor,
            **kwargs,
        )

    return make


def turn(built, text="hi", *, at=NOW, conversation="conv-1"):
    return asyncio.run(built.turn(USER, text, at, None, conversation))


def results(model, call=1):
    return [
        json.loads(m.content) for m in model.seen[call] if isinstance(m, ToolMessage)
    ]


def system_of(model):
    return next(m.content for m in model.seen[0] if m.type == "system")


def memory_of(model) -> dict:
    system = system_of(model)
    body = system.split("<memory>\n", 1)[1].split("\n</memory>", 1)[0]
    return json.loads(body.split("\n", 1)[1])


def save(stores, profile):
    asyncio.run(stores.profiles.save(USER, profile))


def scents_profile(liked=("bergamot",), avoided=("oud",)):
    return Profile().set(
        ScentsFact(
            liked=tuple(ScentNote(note=n) for n in liked),
            avoided=tuple(ScentNote(note=n) for n in avoided),
            confirmed_at=NOW,
        ),
        NOW,
    )


def quiz_profile(**changes):
    answers = FragranceAnswers(
        **{
            "version": 1,
            "notes": ("citrus",),
            "moods": ("unsure",),
            "impressions": ("unsure",),
            "occasions": ("work",),
            "projection": "unsure",
            "favourites": (
                Favorite(label="Unique private perfume", provider_id="fav-secret-id"),
            ),
            "avoids": ("smoke",),
            **changes,
        }
    )
    fact = FragranceFact(
        version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
    )
    return Profile().set(fact, NOW)


def perfume(id, **changes):
    values = {
        "id": id,
        "house": "Maison",
        "name": f"Name {id}",
        "concentration": "EDP",
        "family": "Citrus",
        "accords": ("citrus",),
        "key_notes": ("bergamot", "lemon", "neroli", "vetiver", "musk", "amber"),
        "projection": 4,
        "source_url": "https://10ml.example/secret-link",
        "character": "PROVIDER WHY TEXT",
        **changes,
    }
    return FragranceProfile(**values)


def page(*items, **flags):
    return FragrancePage(items=items, next_cursor=None, total=len(items), **flags)


# --- the flag


def test_each_fragrance_tool_has_its_description():
    for name in FRAGRANCE_TOOLS:
        assert TOOL_DESCRIPTIONS[name].strip()


def test_the_fragrance_tools_are_absent_with_the_flag_off(build):
    model = asked("Hi.")
    turn(build(model, fragrance=False))
    assert not set(FRAGRANCE_TOOLS) & set(model.bound[0])


def test_the_fragrance_tools_are_offered_with_the_flag_on(build):
    model = asked("Hi.")
    turn(build(model))
    assert set(FRAGRANCE_TOOLS) <= set(model.bound[0])
    # the garment tools are untouched
    assert "search_garment" in model.bound[0]


def test_with_the_flag_off_no_fragrance_reaches_the_memory(build, stores):
    save(stores, scents_profile())
    model = asked("Hi.")
    turn(build(model, fragrance=False))
    system = system_of(model)
    assert '"fragrance":' not in system and "bergamot" not in system


# --- the model's view of the taste


def test_the_memory_carries_the_stated_scents_compactly(build, stores):
    save(stores, scents_profile())
    model = asked("Hi.")
    turn(build(model))
    memory = memory_of(model)
    assert memory["fragrance"] == {
        "liked": ["bergamot"],
        "avoided": ["oud"],
        "occasions": [],
        "fragrance_free": False,
        "source": "scents",
    }
    assert "scents" not in memory
    assert "confirmed_at" not in json.dumps(memory["fragrance"])


def test_the_memory_carries_the_quiz_summary_never_its_answers(build, stores):
    save(stores, quiz_profile())
    model = asked("Hi.")
    turn(build(model))
    memory = memory_of(model)
    fragrance = memory["fragrance"]
    assert set(fragrance) == {
        "liked",
        "avoided",
        "occasions",
        "fragrance_free",
        "source",
    }
    assert fragrance["source"] == "quiz"
    assert fragrance["occasions"] == ["the office"]
    assert fragrance["liked"] and fragrance["avoided"]
    system = system_of(model)
    # no answers, scores, moods, affinities or favourites
    for secret in (
        "Unique private perfume",
        "fav-secret-id",
        "preferences",
        "affinities",
        "percent",
        "moods",
        "impressions",
        "answers",
    ):
        assert secret not in system


def test_a_fragrance_free_quiz_is_shown_as_such():
    fragrance = fragrance_context(quiz_profile(avoids=("no-fragrance",)))
    assert fragrance["fragrance_free"] is True


def test_no_fragrance_taste_shows_no_entry():
    assert fragrance_context(Profile()) == {}


# --- find


def test_a_find_returns_compact_lines_never_links_or_provider_text(build, stores):
    save(stores, scents_profile())
    stores.discovery.pages["recommend"] = page(perfume("p1"))
    model = asked(("find_fragrances", {"mode": "recommend"}), "Here you go.")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "results"
    assert found["taste_used"] == ["the scents you told us"]
    assert found["generic"] is False and found["relaxed"] is False
    assert found["nothing_matched"] is False
    [line] = found["fragrances"]
    assert line == {
        "id": "p1",
        "name": "Name p1",
        "house": "Maison",
        "concentration": "EDP",
        "family": "Citrus",
        "notes": ["bergamot", "lemon", "neroli", "vetiver", "musk"],
        "projection": "Prominent",
        "reasons": line["reasons"],
        "fit": "match",
    }
    assert line["reasons"]
    text = json.dumps(found)
    for leaked in ("10ml.example", "secret-link", "PROVIDER WHY TEXT", "score"):
        assert leaked not in text


def test_a_pick_with_no_reason_is_only_also_in_the_index(build, stores):
    save(stores, scents_profile(liked=("rose",), avoided=()))
    stores.discovery.pages["recommend"] = page(perfume("p1"))
    model = asked(("find_fragrances", {"mode": "recommend"}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["nothing_matched"] is True
    assert found["fragrances"][0]["fit"] == "also_in_index"
    assert "also in the index" in found["say"]


def test_generic_picks_are_said_to_be_popular_not_personal(build, stores):
    save(stores, scents_profile())
    stores.discovery.pages["recommend"] = page(perfume("p1"), generic=True)
    model = asked(("find_fragrances", {"mode": "recommend"}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["generic"] is True
    assert "not personalised" in found["say"]


def test_pyramid_notes_stand_in_when_there_are_no_key_notes(build, stores):
    save(stores, scents_profile(avoided=()))
    pyramid = NotePyramid(top=("bergamot",), heart=("iris",), base=("musk",))
    stores.discovery.pages["search"] = page(
        perfume("p1", key_notes=None, pyramid=pyramid, projection=None)
    )
    model = asked(
        ("find_fragrances", {"mode": "search", "liked_notes": ["bergamot"]}), "Ok."
    )
    turn(build(model))
    [line] = results(model)[0]["fragrances"]
    assert line["notes"] == ["bergamot", "iris", "musk"]
    assert "projection" not in line


@pytest.mark.parametrize(
    ("setup", "status", "words"),
    [
        (
            lambda d: d.lookups.update({"Unknown": FragranceNotInIndex()}),
            "not_in_index",
            "10ML does not cover",
        ),
        (
            lambda d: d.lookups.update(
                {
                    "Named": FragranceLookup(
                        status="other_version", profile=perfume("p9")
                    )
                }
            ),
            "other_version",
            "never as the one they asked for",
        ),
        (
            lambda d: d.fail.update({"get": FragranceCatalogUnavailable()}),
            "unavailable",
            "did not answer",
        ),
    ],
    ids=["not in index", "other version", "unavailable"],
)
def test_the_lookup_statuses_reach_the_model_as_distinct_reasons(
    build, stores, setup, status, words
):
    setup(stores.discovery)
    name = "Unknown" if status == "not_in_index" else "Named"
    model = asked(
        ("find_fragrances", {"mode": "similar", "like_name": name}),
        "Ok.",
    )
    turn(build(model))
    [found] = results(model)
    assert found["status"] == status
    assert words in found["say"]
    if status == "not_in_index":
        assert "outage" in found["say"] and "lookalike" in found["say"]
        assert found["fragrances"] == []
    if status == "other_version":
        assert found["fragrances"][0]["fit"] == "other_version"


def test_fragrance_free_says_discovery_is_off_but_lookups_work(build, stores):
    save(stores, quiz_profile(avoids=("no-fragrance",)))
    model = asked(("find_fragrances", {"mode": "recommend"}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "fragrance_free"
    assert "looked up" in found["say"]
    assert stores.discovery.calls == []


def test_a_cold_start_returns_the_one_question_to_ask(build, stores):
    model = asked(("find_fragrances", {"mode": "recommend"}), "Which scents?")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "needs_question"
    assert found["question"] == "scents"
    assert "exactly this one question" in found["say"]
    assert stores.discovery.calls == []


def test_too_many_avoided_notes_is_a_reason_that_never_echoes_them(build, stores):
    notes = [f"secretnote{i}" for i in range(9)]
    model = asked(
        ("find_fragrances", {"mode": "search", "avoided_notes": notes}), "Ok."
    )
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "too_many_terms"
    assert "secretnote" not in json.dumps(found)
    assert stores.discovery.calls == []


def test_similar_without_a_fragrance_asks_for_one(build):
    model = asked(("find_fragrances", {"mode": "similar"}), "Which one?")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "needs_a_fragrance"


def test_a_gift_search_ignores_the_saved_taste_and_marks_the_turn(build, stores):
    save(stores, scents_profile())
    stores.discovery.pages["search"] = page(perfume("p1"))
    model = asked(
        (
            "find_fragrances",
            {
                "mode": "search",
                "liked_notes": ["rose"],
                "for_someone_else": True,
            },
        ),
        "Ok.",
    )
    turn(build(model))
    [found] = results(model)
    assert found["taste_used"][0].startswith("this request only")
    [(_, sent)] = stores.discovery.calls
    assert "oud" not in sent["notes_exclude"]


# --- inspect


def test_inspect_returns_compact_items_with_the_assumed_version_named(build, stores):
    save(stores, scents_profile(avoided=("vetiver",)))
    stores.discovery.lookups["Aventus"] = FragranceLookup(
        status="assumed_concentration", profile=perfume("p1")
    )
    model = asked(
        ("inspect_fragrances", {"names": ["Aventus"], "houses": ["Creed"]}), "Ok."
    )
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "results"
    [item] = found["fragrances"]
    assert item["status"] == "assumed_concentration"
    assert item["concentration"] == "EDP"
    assert item["conflicts"] == ["Has vetiver, which you avoid."]
    assert "which version" in found["say"]
    text = json.dumps(found)
    assert "secret-link" not in text and "PROVIDER WHY TEXT" not in text
    [(_, ref)] = stores.discovery.calls
    assert ref.name == "Aventus" and ref.house == "Creed"


def test_inspect_says_not_in_index_and_unavailable_apart(build, stores):
    model = asked(("inspect_fragrances", {"names": ["Chanel No 5"]}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["fragrances"][0]["status"] == "not_in_index"
    assert "10ML does not cover" in found["say"]

    stores.discovery.fail["get"] = FragranceCatalogUnavailable()
    model = asked(("inspect_fragrances", {"names": ["Aventus"]}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "unavailable"


def test_inspect_with_no_name_or_too_many_asks_to_narrow(build, stores):
    model = asked(
        [
            ("inspect_fragrances", {"names": ["  "]}),
            ("inspect_fragrances", {"names": [f"secret{i}" for i in range(5)]}),
        ],
        "Ok.",
    )
    turn(build(model))
    empty, many = results(model)
    assert empty["status"] == "needs_a_fragrance"
    assert many["status"] == "too_many_terms"
    assert "secret" not in json.dumps(many)
    assert stores.discovery.calls == []


def test_a_rejected_name_in_a_lookup_is_a_reason_not_a_crash(build, stores):
    stores.discovery.lookups["Long"] = FragranceQueryRejected()
    model = asked(("inspect_fragrances", {"names": ["Long"]}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found["status"] == "too_many_terms"


# --- the cap


def test_fragrance_calls_count_against_the_turns_cap(build, stores):
    save(stores, scents_profile())
    calls = [("find_fragrances", {"mode": "recommend"}) for _ in range(5)]
    model = asked(calls, "Enough.")
    turn(build(model))
    answered = results(model)
    # 3 provider calls a turn, then the tool says so; the 5th call is over the cap
    assert [a.get("status") for a in answered[:4]] == [
        "results",
        "results",
        "results",
        "budget_spent",
    ]
    assert "next message" in answered[3]["say"]
    assert answered[4]["error"] == "too_many_tool_calls"
    assert stores.discovery.methods().count("recommend") == 3


def test_a_cold_start_turn_with_searches_and_a_save_fits_under_the_cap(build, stores):
    stores.discovery.pages["search"] = page(perfume("p1"))
    model = asked(
        ("find_fragrances", {"mode": "search"}),
        ("find_fragrances", {"mode": "search", "liked_notes": ["bergamot"]}),
        (
            "save_profile_facts",
            {
                "facts": {"country": "CA"},
                "evidence": [{"field": "country", "literal_text": "Canada"}],
            },
        ),
        "Done.",
    )
    turn(build(model), "I like bergamot, I live in Canada")
    found = results(model, 3)
    assert all("error" not in r for r in found)
    assert found[0]["status"] == "needs_question"
    assert found[1]["status"] == "results"
    assert found[2]["saved"] is True


def test_two_finds_in_one_turn_share_the_three_provider_calls(build, stores):
    stores.discovery.lookups["Seed"] = FragranceLookup(
        status="found", profile=perfume("seed")
    )
    stores.discovery.pages["similar"] = page(perfume("p1"))
    stores.discovery.pages["search"] = page(perfume("p2"))
    model = asked(
        [
            ("find_fragrances", {"mode": "similar", "like_name": "Seed"}),
            ("find_fragrances", {"mode": "search", "liked_notes": ["rose"]}),
            ("inspect_fragrances", {"names": ["Seed"]}),
        ],
        "Ok.",
    )
    turn(build(model))
    first, second, third = results(model)
    assert first["status"] == "results" and second["status"] == "results"
    assert third["status"] == "budget_spent"
    assert stores.discovery.methods() == ["get", "similar", "search"]


def test_the_budget_is_fresh_each_turn(build, stores):
    save(stores, scents_profile())
    built = build(asked(*[("find_fragrances", {"mode": "recommend"})] * 3, "a"))
    turn(built)
    model = asked(("find_fragrances", {"mode": "recommend"}), "b")
    built._chat = lambda: model
    turn(built)
    assert results(model)[0]["status"] == "results"
    assert stores.discovery.methods().count("recommend") == 4


# --- flag off: nothing changes


def test_with_the_flag_off_the_prompt_is_unchanged(build):
    from coolhunter_api.infrastructure.shopper_agent import FRAGRANCE_PROMPT

    off, on = asked("Hi."), asked("Hi.")
    built_off = build(off, fragrance=False)
    built_on = build(on)
    turn(built_off)
    turn(built_on)
    assert FRAGRANCE_PROMPT not in system_of(off)
    assert "fragrance" not in system_of(off).casefold()
    assert FRAGRANCE_PROMPT in system_of(on)
    plain = build(asked("Hi."), fragrance=False)
    assert built_off.prompt_version == plain.prompt_version
    assert built_on.prompt_version != built_off.prompt_version


def test_with_the_flag_off_a_fragrance_call_is_unknown_and_marks_nothing(build, stores):
    model = asked(
        [
            (
                "save_profile_facts",
                {
                    "facts": {"country": "CA"},
                    "evidence": [{"field": "country", "literal_text": "Canada"}],
                },
            ),
            ("find_fragrances", {"mode": "search", "for_someone_else": True}),
        ],
        "Ok.",
    )
    turn(build(model, fragrance=False), "I live in Canada")
    saved, unknown = results(model)
    assert saved["saved"] is True
    assert unknown == {"error": "unknown_tool"}
    assert asyncio.run(stores.profiles.load(USER)).country is not None


def test_a_gift_find_refuses_a_self_save_in_the_same_answer(build, stores):
    model = asked(
        [
            (
                "save_profile_facts",
                {
                    "facts": {"country": "CA"},
                    "evidence": [{"field": "country", "literal_text": "Canada"}],
                },
            ),
            (
                "find_fragrances",
                {"mode": "search", "liked_notes": ["rose"], "for_someone_else": True},
            ),
        ],
        "Ok.",
    )
    turn(build(model), "for my sister in Canada")
    saved, _ = results(model)
    assert saved == {"saved": False, "error": "for_someone_else"}
    assert asyncio.run(stores.profiles.load(USER)).country is None


# --- the review's smaller points


def test_the_memory_says_the_quiz_occasions_in_words(build, stores):
    save(stores, quiz_profile())
    model = asked("Hi.")
    turn(build(model))
    assert memory_of(model)["fragrance"]["occasions"] == ["the office"]


def test_the_find_description_says_the_saved_taste_is_applied():
    assert (
        "saved taste is applied automatically" in TOOL_DESCRIPTIONS["find_fragrances"]
    )


def test_another_value_error_is_not_read_as_needing_a_fragrance(build, stores):
    async def broken(*args, **kwargs):
        raise ValueError("something else")

    stores.discovery.recommend = broken
    save(stores, scents_profile())
    model = asked(("find_fragrances", {"mode": "recommend"}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert found.get("status") != "needs_a_fragrance"


def test_inspect_compares_picks_by_their_ids_without_a_name_lookup(build, stores):
    from coolhunter_api.domain.fragrance import FragranceComparison

    stores.discovery.comparison = FragranceComparison(
        perfumes=(perfume("p1"), perfume("p2")),
        shared_notes=("bergamot",),
        unique_notes={"p1": ("iris",), "p2": ("oud",)},
        shared_accords=("citrus",),
        differences=("PROVIDER DIFFERENCE TEXT",),
        closeness="PROVIDER CLOSENESS TEXT",
    )
    model = asked(("inspect_fragrances", {"ids": ["p1", "p2"], "compare": True}), "Ok.")
    turn(build(model))
    [found] = results(model)
    assert stores.discovery.methods() == ["compare"]
    assert found["comparison"] == {
        "compared": ["p1", "p2"],
        "shared_notes": ["bergamot"],
        "unique_notes": {"p1": ["iris"], "p2": ["oud"]},
        "shared_accords": ["citrus"],
    }
    text = json.dumps(found)
    for leaked in ("PROVIDER", "differences", "closeness", "score", "secret-link"):
        assert leaked not in text
    assert [f["in_comparison"] for f in found["fragrances"]] == [True, True]


# --- saving the scents a person states


def save_call(liked=(), avoided=(), evidence="", **extra):
    def scents(notes):
        return [n if isinstance(n, dict) else {"note": n} for n in notes]

    return (
        "save_scents",
        {
            "liked": scents(liked),
            "avoided": scents(avoided),
            "evidence": evidence,
            **extra,
        },
    )


def stored(stores):
    return asyncio.run(stores.profiles.load(USER))


LOVE_HATE = "I love vanilla and hate patchouli"


def test_stated_scents_are_saved_at_once_and_the_result_says_what(build, stores):
    model = asked(
        save_call(
            ["Vanilla"],
            [{"note": "patchouli", "scent_class": "smoke"}],
            evidence=LOVE_HATE,
        ),
        "Saved.",
    )
    turn(build(model), LOVE_HATE)
    [result] = results(model)
    assert result["saved"] is True and result["changed"] is True
    assert result["liked"] == ["vanilla"] and result["avoided"] == ["patchouli"]
    assert "My Fragrance" in result["say"]
    scents = stored(stores).scents
    assert scents.liked == (ScentNote(note="vanilla", scent_class="sweet"),)
    # the table's class, not the model's
    assert scents.avoided == (ScentNote(note="patchouli", scent_class="moss"),)
    assert len(stores.profiles.saves) == 1
    # the next model call of the turn sees the saved taste
    second = next(m.content for m in model.seen[1] if m.type == "system")
    assert '"vanilla"' in second


def test_an_unknown_note_keeps_the_model_s_class_as_a_guess(build, stores):
    message = "I really like ambroxan"
    model = asked(
        save_call([{"note": "ambroxan", "scent_class": "woods"}], evidence=message),
        "Saved.",
    )
    turn(build(model), message)
    assert results(model)[0]["saved"] is True
    [note] = stored(stores).scents.liked
    assert note == ScentNote(note="ambroxan", scent_class="woods", guessed=True)


def test_a_class_outside_the_eleven_is_stored_as_none(build, stores):
    message = "I really like ambroxan"
    model = asked(
        save_call([{"note": "ambroxan", "scent_class": "woody"}], evidence=message),
        "Saved.",
    )
    turn(build(model), message)
    assert results(model)[0]["saved"] is True
    assert stored(stores).scents.liked == (ScentNote(note="ambroxan"),)


def test_a_quiz_on_file_refuses_the_save_and_the_notes_still_search(build, stores):
    save(stores, quiz_profile())
    stores.discovery.pages["search"] = page(perfume("p1"))
    model = asked(
        [
            save_call(["vanilla"], evidence="I love vanilla"),
            ("find_fragrances", {"mode": "search", "liked_notes": ["vanilla"]}),
        ],
        "Ok.",
    )
    before = len(stores.profiles.saves)
    turn(build(model), "I love vanilla, find me something")
    refused, found = results(model)
    assert refused["saved"] is False and refused["error"] == "quiz_on_file"
    assert "this search only" in refused["say"]
    assert "My Fragrance" in refused["say"]
    assert found["status"] == "results"
    assert len(stores.profiles.saves) == before
    assert stored(stores).scents is None


def test_a_quiz_saved_meanwhile_still_refuses_the_save(build, stores):
    class QuizArrives(InMemoryProfileStore):
        async def load(self, user_key):
            return Profile()

    stores.profiles = QuizArrives()
    asyncio.run(stores.profiles.save(USER, quiz_profile()))
    model = asked(save_call(["vanilla"], evidence="I love vanilla"), "Ok.")
    turn(build(model), "I love vanilla")
    assert results(model)[0]["error"] == "quiz_on_file"
    assert asyncio.run(stores.profiles.mutate(USER, lambda p: p)).scents is None


@pytest.mark.parametrize(
    ("message", "extra", "error"),
    [
        ("my sister loves oud", {}, "whose_unclear"),
        ("she loves oud", {}, "whose_unclear"),
        ("oud", {"for_someone_else": True}, "for_someone_else"),
    ],
)
def test_a_scent_of_someone_else_is_never_saved(build, stores, message, extra, error):
    model = asked(save_call(["oud"], evidence="oud", **extra), "Ok.")
    turn(build(model), message)
    [result] = results(model)
    assert result["saved"] is False and result["error"] == error
    assert "oud" not in json.dumps(result) and "sister" not in json.dumps(result)
    assert stored(stores).scents is None


def test_a_gift_find_in_the_same_answer_refuses_a_scent_save(build, stores):
    model = asked(
        [
            save_call(["oud"], evidence="oud"),
            (
                "find_fragrances",
                {"mode": "search", "liked_notes": ["oud"], "for_someone_else": True},
            ),
        ],
        "Ok.",
    )
    turn(build(model), "something with oud")
    saved, _ = results(model)
    assert saved["error"] == "for_someone_else"
    assert stored(stores).scents is None


def test_a_scent_save_for_someone_else_marks_the_turn(build, stores):
    model = asked(
        [
            (
                "save_profile_facts",
                {
                    "facts": {"country": "CA"},
                    "evidence": [{"field": "country", "literal_text": "Canada"}],
                },
            ),
            save_call(["oud"], evidence="oud", for_someone_else=True),
        ],
        "Ok.",
    )
    turn(build(model), "oud, shipped to Canada")
    saved, _ = results(model)
    assert saved == {"saved": False, "error": "for_someone_else"}


def test_an_unsupported_note_is_refused_by_its_place_and_never_echoed(build, stores):
    model = asked(
        save_call(["vanilla", "secretrose"], evidence="I love vanilla"), "Ok."
    )
    turn(build(model), "I love vanilla")
    [result] = results(model)
    assert result["saved"] is False and result["error"] == "unsupported"
    assert result["liked"] == [1] and result["avoided"] == []
    assert "own words" in result["resend"]
    assert "secretrose" not in json.dumps(result)
    assert "Never say" in result["say"]
    assert stored(stores).scents is None


@pytest.mark.parametrize(
    ("liked", "avoided", "error"),
    [
        ([f"n{i}" for i in range(9)], [], "too_many"),
        (["vanilla"], ["vanilla"], "conflict"),
        ([], [], "nothing_to_save"),
    ],
)
def test_other_refusals_are_reasons_the_model_can_act_on(
    build, stores, liked, avoided, error
):
    model = asked(save_call(liked, avoided, evidence="vanilla"), "Ok.")
    turn(build(model), "vanilla")
    [result] = results(model)
    assert result["saved"] is False and result["error"] == error
    assert result["say"]
    assert stored(stores).scents is None


def test_with_the_flag_off_save_scents_is_an_unknown_tool(build, stores):
    model = asked(save_call(["vanilla"], evidence="I love vanilla"), "Ok.")
    turn(build(model, fragrance=False), "I love vanilla")
    assert results(model) == [{"error": "unknown_tool"}]
    assert stored(stores).scents is None


def test_a_save_uses_the_tool_cap_but_not_the_provider_calls(build, stores):
    save(stores, scents_profile())
    model = asked(
        [
            *[("find_fragrances", {"mode": "recommend"})] * 3,
            save_call(["vanilla"], evidence="I love vanilla"),
            save_call(["rose"], evidence="rose"),
        ],
        "Ok.",
    )
    turn(build(model), "I love vanilla")
    answered = results(model)
    assert [a.get("status") for a in answered[:3]] == ["results"] * 3
    assert answered[3]["saved"] is True
    assert answered[4]["error"] == "too_many_tool_calls"


def test_the_save_description_carries_the_rules():
    words = TOOL_DESCRIPTIONS["save_scents"]
    for rule in ("own words", "someone else", "My Fragrance", "Never say"):
        assert rule in words


# --- the cold start: at most two questions per task, kept in the checkpoint


RECOMMEND = ("find_fragrances", {"mode": "recommend"})


def next_turn(built, *steps, text="hi", **kwargs):
    model = asked(*steps)
    built._chat = lambda: model
    turn(built, text, **kwargs)
    return model


def fragrance_state(built, user=USER):
    config = {"configurable": {"thread_id": user}}
    values = asyncio.run(built._graph.aget_state(config)).values
    return values.get("fragrance_pending")


def test_the_cold_start_asks_scents_then_occasion_then_searches(build, stores):
    from coolhunter_api.application.agent_context import FRAGRANCE_QUESTIONS

    stores.discovery.pages["recommend"] = page(perfume("p1"))
    built = build(asked("unused"))
    first = next_turn(built, RECOMMEND, "Which scents?", text="recommend a perfume")
    [found] = results(first)
    assert found["question"] == "scents"
    assert found["ask"] == FRAGRANCE_QUESTIONS["scents"]
    assert FRAGRANCE_QUESTIONS["scents"] in found["say"]
    second = next_turn(built, RECOMMEND, "What for?", text="not sure")
    [found] = results(second)
    assert found["question"] == "occasion"
    assert found["ask"] == FRAGRANCE_QUESTIONS["occasion"]
    assert stores.discovery.calls == []
    third = next_turn(built, RECOMMEND, "Here.", text="no idea")
    [found] = results(third)
    assert found["status"] == "results"
    assert stores.discovery.methods() == ["recommend"]
    # results end the task: the next cold start asks again from the start
    assert not fragrance_state(built)
    fourth = next_turn(built, RECOMMEND, "Which scents?", text="another one?")
    assert results(fourth)[0]["question"] == "scents"


def test_an_answered_question_leads_to_a_search_and_ends_the_task(build, stores):
    stores.discovery.pages["search"] = page(perfume("p1"))
    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?")
    model = next_turn(
        built,
        ("find_fragrances", {"mode": "search", "liked_notes": ["bergamot"]}),
        "Here.",
        text="bergamot",
    )
    assert results(model)[0]["status"] == "results"
    assert not fragrance_state(built)


def test_an_occasion_answer_skips_the_occasion_question(build, stores):
    stores.discovery.pages["recommend"] = page(perfume("p1"))
    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?")
    model = next_turn(
        built,
        ("find_fragrances", {"mode": "recommend", "occasion": "office"}),
        "Here.",
        text="no idea, it's for work",
    )
    assert results(model)[0]["status"] == "results"


def test_a_question_is_asked_once_per_turn_and_not_advanced_within_it(build, stores):
    built = build(asked("unused"))
    model = next_turn(built, [RECOMMEND, RECOMMEND], "Which scents?")
    assert [r["question"] for r in results(model)] == ["scents", "scents"]
    later = next_turn(built, RECOMMEND, "What for?", text="skip")
    assert results(later)[0]["question"] == "occasion"


def test_the_questions_asked_belong_to_their_conversation(build, stores):
    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?", conversation="conv-1")
    other = next_turn(built, RECOMMEND, "Which scents?", conversation="conv-2")
    assert results(other)[0]["question"] == "scents"
    state = fragrance_state(built)
    assert set(state) == {"conv-1", "conv-2"}
    assert state["conv-1"]["asked"] == ["scents"]


def test_stale_questions_are_forgotten_at_the_next_turn(build, stores):
    from datetime import timedelta

    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?")
    later = next_turn(built, RECOMMEND, "Which scents?", at=NOW + timedelta(days=31))
    assert results(later)[0]["question"] == "scents"


def test_expire_pending_drops_the_questions_asked(build, stores):
    from datetime import timedelta

    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?")
    assert asyncio.run(built.expire_pending(NOW - timedelta(days=30))) == 0
    assert asyncio.run(built.expire_pending(NOW + timedelta(seconds=1))) == 1
    assert not fragrance_state(built)
    later = next_turn(built, RECOMMEND, "Which scents?")
    assert results(later)[0]["question"] == "scents"


def test_a_checkpoint_with_only_the_old_pending_shape_loads(build, stores):
    from datetime import timedelta

    saver = InMemorySaver()
    old = build(asked("unused"), saver=saver)
    config = {"configurable": {"thread_id": USER}}
    asyncio.run(
        old._graph.aupdate_state(
            config,
            {
                "turns": [{"role": "user", "text": "hi"}],
                "pending": {"conv-9": {"at": NOW.isoformat(), "search": {}}},
            },
            as_node="finish",
        )
    )
    assert fragrance_state(old) is None
    # the daily sweep reads it without adding the new key
    assert asyncio.run(old.expire_pending(NOW - timedelta(days=1))) == 0
    assert fragrance_state(old) is None
    built = build(asked("unused"), saver=saver)
    model = next_turn(built, RECOMMEND, "Which scents?")
    assert results(model)[0]["question"] == "scents"
    assert fragrance_state(built)["conv-1"]["asked"] == ["scents"]


def test_a_turn_without_a_fragrance_call_leaves_the_questions_as_they_were(
    build, stores
):
    from datetime import timedelta

    saver = InMemorySaver()
    built = build(asked("unused"), saver=saver)
    next_turn(built, RECOMMEND, "Which scents?")
    before = fragrance_state(built)
    assert before["conv-1"]["asked"] == ["scents"]
    next_turn(built, "Hello again.", at=NOW + timedelta(hours=1))
    assert fragrance_state(built) == before
    # nor does a shopper with the tools off, on the same thread
    off = build(asked("unused"), fragrance=False, saver=saver)
    next_turn(off, "Hi.", at=NOW + timedelta(hours=2))
    assert fragrance_state(built) == before


def test_with_the_flag_off_no_fragrance_state_is_written(build, stores):
    built = build(asked("unused"), fragrance=False)
    next_turn(built, "Hi.")
    assert fragrance_state(built) is None


def test_a_gift_cold_start_asks_about_the_person_it_is_for(build, stores):
    model = asked(
        ("find_fragrances", {"mode": "recommend", "for_someone_else": True}),
        "Which scents does she like?",
    )
    turn(build(model), "a perfume for my sister")
    [found] = results(model)
    assert found["question"] == "scents"
    assert "the person it is for" in found["say"]


# --- final review: a gift's scope lasts across turns, notes are notes


GIFT_RECOMMEND = ("find_fragrances", {"mode": "recommend", "for_someone_else": True})


def test_scents_said_the_turn_after_a_gift_question_are_not_saved(build, stores):
    built = build(asked("unused"))
    first = next_turn(
        built, GIFT_RECOMMEND, "Which scents?", text="a perfume for my sister"
    )
    assert results(first)[0]["question"] == "scents"
    second = next_turn(
        built,
        save_call(["vanilla"], ["oud"], evidence="vanilla, no oud"),
        "Ok.",
        text="vanilla, no oud",
    )
    [result] = results(second)
    assert result == {
        "saved": False,
        "error": "for_someone_else",
        "say": GIFT_SCOPE_SAY,
    }
    assert stored(stores).scents is None
    assert stores.profiles.saves == []


def test_a_gift_request_after_a_declined_own_question_asks_scents_again(build, stores):
    built = build(asked("unused"))
    next_turn(built, RECOMMEND, "Which scents?")
    gift = next_turn(built, GIFT_RECOMMEND, "Which scents?", text="it's for my sister")
    assert results(gift)[0]["question"] == "scents"
    assert fragrance_state(built)["conv-1"] == {
        "at": NOW.isoformat(),
        "asked": ["scents"],
        "scope": "other",
    }
    # and back to their own: the gift's questions are not theirs
    own = next_turn(built, RECOMMEND, "Which scents?", text="and one for me")
    assert results(own)[0]["question"] == "scents"


def test_a_gift_s_scope_outlasts_its_results(build, stores):
    stores.discovery.pages["search"] = page(perfume("p1"))
    built = build(asked("unused"))
    next_turn(
        built,
        (
            "find_fragrances",
            {"mode": "search", "liked_notes": ["rose"], "for_someone_else": True},
        ),
        "Here.",
        text="something with rose for my mum",
    )
    later = next_turn(
        built, save_call(["vanilla"], evidence="vanilla"), "Ok.", text="vanilla too"
    )
    assert results(later)[0]["error"] == "for_someone_else"


def test_an_entry_without_a_scope_reads_as_their_own(build, stores):
    saver = InMemorySaver()
    built = build(asked("unused"), saver=saver)
    config = {"configurable": {"thread_id": USER}}
    asyncio.run(
        built._graph.aupdate_state(
            config,
            {
                "fragrance_pending": {
                    "conv-1": {"at": NOW.isoformat(), "asked": ["scents"]}
                }
            },
            as_node="finish",
        )
    )
    model = next_turn(
        built,
        [RECOMMEND, save_call(["vanilla"], evidence="I love vanilla")],
        "Ok.",
        text="I love vanilla",
    )
    found, saved = results(model)
    assert found["question"] == "occasion"
    assert saved["saved"] is True


def test_a_phrase_is_never_saved_or_sent(build, stores):
    message = "I love vanilla and really hate patchouli"
    model = asked(
        [
            save_call(
                ["vanilla and hate patchouli"],
                ["really hate patchouli"],
                evidence=message,
            ),
            (
                "find_fragrances",
                {"mode": "search", "avoided_notes": ["really hate patchouli"]},
            ),
        ],
        "Ok.",
    )
    turn(build(model), message)
    saved, found = results(model)
    assert saved["error"] == "not_a_note"
    assert saved["liked"] == [0] and saved["avoided"] == [0]
    assert saved["say"]
    assert found["error"] == "bad_input"
    assert found["problems"] == ["avoided_notes.0: not a note"]
    assert "patchouli" not in json.dumps([saved, found])
    assert stored(stores).scents is None
    assert stores.discovery.calls == []


def test_notes_of_several_words_still_save_and_search(build, stores):
    stores.discovery.pages["search"] = page(perfume("p1"))
    message = "I love lily of the valley and tonka bean, not sea salt"
    model = asked(
        [
            save_call(
                ["lily of the valley", "tonka bean"], ["sea salt"], evidence=message
            ),
            (
                "find_fragrances",
                {"mode": "search", "liked_notes": ["white floral", "tonka bean"]},
            ),
        ],
        "Ok.",
    )
    turn(build(model), message)
    saved, found = results(model)
    assert saved["saved"] is True
    assert found["status"] == "results"


def test_bare_strings_are_notes(build, stores):
    model = asked(
        ("save_scents", {"liked": ["vanilla"], "evidence": "I love vanilla"}), "Ok."
    )
    turn(build(model), "I love vanilla")
    assert results(model)[0]["saved"] is True
    assert [n.note for n in stored(stores).scents.liked] == ["vanilla"]


def test_the_save_description_names_a_phrase_refusal():
    assert "not_a_note" in TOOL_DESCRIPTIONS["save_scents"]


def test_a_refusal_from_a_gift_s_scope_says_how_to_go_on(build, stores):
    built = build(asked("unused"))
    next_turn(built, GIFT_RECOMMEND, "Which scents?", text="a perfume for my sister")
    later = next_turn(
        built,
        save_call(["vanilla"], evidence="I love vanilla"),
        "Ok.",
        text="I love vanilla",
    )
    [result] = results(later)
    assert result["saved"] is False and result["error"] == "for_someone_else"
    assert "whose taste" in result["say"]
    assert "for themselves first" in result["say"]
    assert "vanilla" not in json.dumps(result)


def test_a_same_turn_gift_refusal_is_unchanged(build, stores):
    model = asked(save_call(["oud"], evidence="oud", for_someone_else=True), "Ok.")
    turn(build(model), "oud")
    assert results(model) == [{"saved": False, "error": "for_someone_else"}]


# --- the fragrances part the turn leaves for the graph


def test_a_find_with_results_leaves_one_part_for_the_reply(build, stores):
    save(stores, scents_profile())
    stores.discovery.pages["recommend"] = page(perfume("p1"), perfume("p2"))
    model = asked(
        ("find_fragrances", {"mode": "recommend", "occasion": "office"}), "Here."
    )
    reply = turn(build(model))
    [part] = reply.fragrances
    assert part["kind"] == "results" and part["search_id"] == ""
    assert part["title"] == "Fragrance picks for office"
    assert [i["id"] for i in part["items"]] == ["p1", "p2"]
    text = json.dumps(part)
    for leaked in ("10ml.example", "PROVIDER WHY TEXT", "secret-link"):
        assert leaked not in text


def test_a_question_leaves_no_part(build, stores):
    model = asked(("find_fragrances", {"mode": "recommend"}), "Which scents?")
    reply = turn(build(model))
    [found] = results(model)
    assert found["status"] == "needs_question"
    assert reply.fragrances == ()


def test_a_compare_of_two_leaves_a_compare_part(build, stores):
    from coolhunter_api.domain.fragrance import FragranceComparison

    stores.discovery.comparison = FragranceComparison(
        perfumes=(perfume("p1"), perfume("p2")),
        shared_notes=("bergamot",),
        unique_notes={"p1": ("iris",), "p2": ("oud",)},
        shared_accords=("citrus",),
        differences=("PROVIDER DIFFERENCE TEXT",),
        closeness="PROVIDER CLOSENESS TEXT",
    )
    model = asked(("inspect_fragrances", {"ids": ["p1", "p2"], "compare": True}), "Ok.")
    reply = turn(build(model))
    [part] = reply.fragrances
    assert part["kind"] == "compare"
    assert [i["id"] for i in part["items"]] == ["p1", "p2"]
    assert "PROVIDER" not in json.dumps(part)


def test_an_inspect_without_compare_leaves_no_part(build, stores):
    stores.discovery.lookups = {}
    model = asked(("inspect_fragrances", {"ids": ["p1"]}), "Ok.")
    assert turn(build(model)).fragrances == ()


def test_with_the_flag_off_no_part_is_possible(build, stores):
    model = asked(("find_fragrances", {"mode": "recommend"}), "Done.")
    reply = turn(build(model, fragrance=False))
    assert reply.fragrances == ()
