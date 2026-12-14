import asyncio
from decimal import Decimal

import pytest
from coolhunter_api.application.colour_study import ASK_SELFIE
from coolhunter_api.application.facts import ASK_CURRENCY
from coolhunter_api.application.forget_me import (
    CONFIRM_FORGET,
    FORGOTTEN,
    NOTHING_DELETED,
)
from coolhunter_api.application.ports import (
    Intent,
    SearchAsk,
    StatedBudget,
    StatedFacts,
    StatedSize,
)
from coolhunter_api.domain.profile import FACT_KINDS
from coolhunter_api.entrypoints import conversation_eval
from coolhunter_api.entrypoints.conversation_eval import SCENARIOS, Models
from coolhunter_api.testing import (
    ScriptedClassifier,
    ScriptedIntentReader,
    ScriptedStylist,
)

PROFILE = Intent(kind="profile")
FORGET = Intent(kind="forget")
FORGET_BUDGET = Intent(kind="forget", facts=StatedFacts(forget=("budget",)))
FORGET_EVERY_KIND = Intent(kind="forget", facts=StatedFacts(forget=FACT_KINDS))
UNDER_80 = Intent(
    kind="profile",
    facts=StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(80))),
)
SIZE_AND_BUDGET = Intent(
    kind="profile",
    facts=StatedFacts(
        sizes=(StatedSize(garment_class="top", value="M"),),
        budget=StatedBudget(kind="max_price", max_price=Decimal(100), currency="EUR"),
    ),
)

FIND_LINEN = Intent(kind="find", query="white linen shirt")
SHOW_MORE = Intent(kind="revise", search=SearchAsk(more=True))
UNDER_50_USD = Intent(
    kind="revise",
    facts=StatedFacts(
        budget=StatedBudget(kind="max_price", max_price=Decimal(50), currency="USD")
    ),
)


def models(reads, choices=(), confirms=()):
    return Models(
        ScriptedIntentReader(reads),
        ScriptedStylist(),
        ScriptedClassifier(choices=choices, confirms=confirms),
    )


# what the AI Gateway models would read, scenario by scenario, when they read right;
# the scripted fakes count their calls, so each run gets its own
RIGHT = {
    "colour_study": lambda: models(
        [Intent(kind="colour_study")], choices=["gold", "tans", "yes"]
    ),
    # the Router may read "what else?" as a colour study request; a saved Season holds
    "after_colour_study": lambda: models(
        [Intent(kind="colour_study")], choices=["gold", "tans", "yes"], confirms=[None]
    ),
    "currency": lambda: models([UNDER_80, PROFILE], confirms=[True]),
    "forget_yes": lambda: models([FORGET], confirms=[True]),
    "forget_no": lambda: models([FORGET], confirms=[False]),
    "forget_scoped": lambda: models([FORGET_BUDGET]),
    # how the Router reads "delete my data": every fact kind named
    "forget_data": lambda: models([FORGET_EVERY_KIND]),
    "stylist_size_and_budget": lambda: models([SIZE_AND_BUDGET]),
    "find_linen_shirt": lambda: models([FIND_LINEN]),
    "show_more": lambda: models([FIND_LINEN, SHOW_MORE]),
    "under_50_dollars": lambda: models([FIND_LINEN, UNDER_50_USD]),
}


def scenario(name):
    return next(s for s in SCENARIOS if s.name == name)


def run(name, models):
    return asyncio.run(conversation_eval.run_script(scenario(name).script, models))


def test_the_scenarios_are_the_planned_ones():
    assert [s.name for s in SCENARIOS] == list(RIGHT)


@pytest.mark.parametrize("name", list(RIGHT))
def test_each_scenario_passes_its_checks_when_the_models_read_right(name):
    outcome = run(name, RIGHT[name]())
    checks = scenario(name).checks(outcome)
    assert checks and all(checks.values()), checks
    turns = len(scenario(name).script.turns)
    assert len(outcome.transcript) == 2 * turns
    assert outcome.transcript[0].startswith("user: ")
    assert outcome.transcript[1].startswith("shopper: ")


def test_the_colour_study_runs_from_the_selfie_ask_to_the_saved_season():
    outcome = run("colour_study", RIGHT["colour_study"]())
    assert outcome.transcript[1] == f"shopper: {ASK_SELFIE}"
    assert outcome.transcript[2] == "user: [selfie] "
    assert str(conversation_eval.COLOUR_SEASON) in outcome.transcript[-1]


def test_the_currency_scenario_asks_for_the_currency_first():
    outcome = run("currency", RIGHT["currency"]())
    assert ASK_CURRENCY in outcome.transcript[1]


def test_forget_me_asks_then_deletes_on_yes_and_keeps_on_no():
    yes = run("forget_yes", RIGHT["forget_yes"]())
    no = run("forget_no", RIGHT["forget_no"]())
    assert yes.transcript[1] == no.transcript[1] == f"shopper: {CONFIRM_FORGET}"
    assert yes.transcript[-1] == f"shopper: {FORGOTTEN}"
    assert no.transcript[-1] == f"shopper: {NOTHING_DELETED}"


def test_an_answer_not_caught_fails_the_colour_study_checks():
    unsure = models([Intent(kind="colour_study")], choices=[None])
    checks = conversation_eval.colour_study_checks(run("colour_study", unsure))
    assert checks == {
        "every_answer_caught": False,
        "season_saved": False,
        "study_finished": False,
    }


def test_an_unsure_yes_deletes_nothing_and_fails_the_forget_checks():
    outcome = run("forget_yes", models([FORGET], confirms=[None]))
    assert conversation_eval.forget_yes_checks(outcome) == {
        "profile_empty": False,
        "conversation_deleted": False,
        "files_deleted": False,
    }


def test_a_yes_misread_as_no_fails_the_forget_no_checks_only_where_it_should():
    deleted = run("forget_no", RIGHT["forget_yes"]())
    assert conversation_eval.forget_no_checks(deleted) == {
        "facts_kept": False,
        "request_dropped": True,
        "conversation_kept": False,
        "files_kept": False,
    }


def test_a_stylist_that_saves_nothing_fails_its_checks():
    outcome = run("stylist_size_and_budget", models([PROFILE]))
    assert conversation_eval.stylist_checks(outcome) == {
        "size_saved": False,
        "budget_saved": False,
    }


def test_a_currency_answer_read_as_something_else_stays_pending():
    unread = models([UNDER_80, Intent(kind="help")], confirms=[None])
    outcome = run("currency", unread)
    assert conversation_eval.currency_checks(outcome)["nothing_pending"] is False


def test_after_the_colour_study_what_else_keeps_the_season_and_asks_no_selfie():
    outcome = run("after_colour_study", RIGHT["after_colour_study"]())
    assert "already" in outcome.transcript[-1]
    assert ASK_SELFIE not in outcome.transcript[-1]


def test_a_redo_misread_from_what_else_fails_the_after_colour_study_checks():
    misread = models(
        [Intent(kind="colour_study")], choices=["gold", "tans", "yes"], confirms=[True]
    )
    checks = conversation_eval.after_colour_study_checks(
        run("after_colour_study", misread)
    )
    assert checks == {
        "every_answer_caught": True,
        "season_kept": True,
        "study_not_restarted": False,
    }


def test_a_scoped_forget_read_as_forget_me_fails_the_scoped_checks():
    outcome = run("forget_scoped", models([FORGET_EVERY_KIND]))
    assert conversation_eval.forget_scoped_checks(outcome) == {
        "budget_forgotten": False,
        "size_kept": True,
        "not_asked_to_delete_everything": False,
        "conversation_kept": True,
    }


def test_delete_my_data_read_as_named_facts_fails_the_data_checks():
    # the Stylist clearing every fact without asking: the bug this scenario guards
    outcome = run("forget_data", models([FORGET_BUDGET]))
    assert conversation_eval.forget_data_checks(outcome)["asked_first"] is False


def test_a_find_keeps_its_query_and_the_page_cursor():
    outcome = run("show_more", RIGHT["show_more"]())
    first, second = outcome.products
    assert "linen" in first["query"]
    assert outcome.catalog_cursors == (None, first["cursor"])
    assert second["cursor"] != first["cursor"]


def test_a_find_misread_as_help_fails_the_finder_checks():
    outcome = run("find_linen_shirt", models([Intent(kind="help")]))
    assert conversation_eval.find_checks(outcome) == {
        "products_part": False,
        "query_has_linen": False,
    }


def test_more_read_as_a_new_find_fails_the_show_more_checks():
    outcome = run("show_more", models([FIND_LINEN]))
    assert conversation_eval.show_more_checks(outcome) == {
        "two_searches": True,
        "reused_cursor": False,
    }


def test_a_new_price_not_read_fails_the_under_50_checks():
    outcome = run("under_50_dollars", models([FIND_LINEN, SHOW_MORE]))
    assert conversation_eval.under_50_checks(outcome) == {
        "two_searches": True,
        "max_price_50": False,
    }
