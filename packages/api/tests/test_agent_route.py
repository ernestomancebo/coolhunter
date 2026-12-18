"""With the model-led shopper on, which messages stay with the code gates."""

import pytest
from coolhunter_api.application.ports import Intent
from coolhunter_api.entrypoints.shopper_graph import choose_route


def route(step=None, has_image=False, study_choice=None, currency_answer=False):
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
    ("gate", "expected"),
    [
        ({}, "agent"),  # whatever the agent reads for itself, forget and study too
        ({"currency_answer": True}, "agent"),  # it asked the question
        ({"step": "awaiting_selfie", "has_image": True}, "colorist"),
        ({"has_image": True}, "coming_soon"),
        ({"step": "q_tan", "study_choice": "yes"}, "colorist"),
        ({"step": "q_tan", "study_choice": "forget"}, "forget"),
        ({"step": "awaiting_selfie", "study_choice": "cancel"}, "colorist"),
    ],
    ids=[
        "the agent reads it",
        "a currency answer",
        "a selfie in the study",
        "an outfit photo",
        "a study answer",
        "forget asked from the study",
        "the study cancelled",
    ],
)
def test_only_the_code_gates_keep_a_message_from_the_agent(gate, expected):
    assert route(**gate) == expected


def test_with_the_flag_off_the_routing_is_unchanged():
    assert choose_route(Intent(kind="find"), None, False, catalog=True) == "finder"
    assert choose_route(Intent(kind="profile"), None, False) == "stylist"
