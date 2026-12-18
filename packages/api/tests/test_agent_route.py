"""With the model-led shopper on, which messages stay with the code gates."""

import pytest
from coolhunter_api.application.ports import Intent
from coolhunter_api.entrypoints.shopper_graph import choose_route


def route(kind, step=None, has_image=False, study_choice=None, currency_answer=False):
    # with the agent there is no Router: the intent is None whatever the message
    return choose_route(
        None,
        step,
        has_image,
        currency_answer,
        study_choice,
        catalog=True,
        agent=True,
    )


@pytest.mark.parametrize(
    "kind", ["find", "revise", "pick", "correction", "profile", "help"]
)
def test_what_the_agent_reads_for_itself_goes_to_the_agent(kind):
    assert route(kind) == "agent"


def test_a_currency_answer_is_the_agents_too_since_it_asked_the_question():
    assert route("profile", currency_answer=True) == "agent"


def test_forgetting_and_the_colour_study_are_the_agents_tools_not_gates():
    assert route("forget") == "agent"
    assert route("colour_study") == "agent"


def test_a_selfie_and_the_studys_own_questions_stay_code_gates():
    assert route("find", step="awaiting_selfie", has_image=True) == "colorist"
    assert route("find", has_image=True) == "coming_soon"
    assert route("find", step="q_tan", study_choice="yes") == "colorist"
    assert route("find", step="q_tan", study_choice="forget") == "forget"
    assert route("find", step="awaiting_selfie", study_choice="cancel") == "colorist"


def test_with_the_flag_off_the_routing_is_unchanged():
    assert choose_route(Intent(kind="find"), None, False, catalog=True) == "finder"
    assert choose_route(Intent(kind="profile"), None, False) == "stylist"
