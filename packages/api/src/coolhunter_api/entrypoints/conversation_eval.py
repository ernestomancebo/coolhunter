"""Scripted shopper conversations for the conversation suite (`entrypoints.evals` runs it).

Each Scenario seeds a Profile, sends its user messages one turn at a time through
the real shopper graph, and returns an Outcome: the transcript and what the stores
hold afterwards. The stores, the selfie inbox and the face analyser are the
in-memory fakes, so nothing is kept and no photo is read; the Router, the Stylist
and the IntentClassifier are what the caller passes (the AI Gateway models in
`evals`, scripted ones in the tests). A scenario's `checks` say, from the Outcome
alone, whether the shopper did what the scenario asks.

The selfie turn sends the fake inbox's bytes to the fake analyser, which measures
a warm, medium study (testing.FAKE_REGION_SAMPLES), so the colour study runs from
its first question to the saved Season without an image.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.colour_study import NOT_CAUGHT, ColourStudyFlow
from coolhunter_api.application.facts import FactsTurn, apply_stated
from coolhunter_api.application.forget_me import ForgetMe
from coolhunter_api.application.ports import (
    IntentClassifier,
    IntentReader,
    StatedBudget,
    StatedFacts,
    StatedSize,
    StudyStep,
    Stylist,
)
from coolhunter_api.domain.colour import StudyAnswers, measure, season_from
from coolhunter_api.domain.profile import Profile
from coolhunter_api.entrypoints.shopper_graph import (
    ShopperDeps,
    build_shopper_graph,
    run_turn,
)
from coolhunter_api.platform.clock import SystemClock
from coolhunter_api.testing import (
    FAKE_REGION_SAMPLES,
    FakeFaceAnalyser,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
    InMemoryProfileStore,
)

_MODEL = ConfigDict(frozen=True, extra="forbid")
USER = "eval-user-key"
OWNER = "user_eval"
SELFIE = f"selfies/{OWNER}/eval-selfie.jpg"


@dataclass(frozen=True)
class Models:
    """The model-backed ports a turn calls."""

    intents: IntentReader
    stylist: Stylist
    classifier: IntentClassifier


class Turn(BaseModel):
    model_config = _MODEL

    text: str = ""
    # the message carries the selfie upload
    selfie: bool = False


class Script(BaseModel):
    """What the user says, turn by turn, and the Facts the Profile holds before."""

    model_config = _MODEL

    turns: tuple[Turn, ...]
    seed: StatedFacts = StatedFacts()


class Outcome(BaseModel):
    model_config = _MODEL

    # "user: ..." and "shopper: ..." lines, in order
    transcript: tuple[str, ...]
    profile: Profile
    # None: no study is going on
    study_step: StudyStep | None
    conversation_kept: bool
    # the user's files in Blob and their selfies were deleted
    files_deleted: bool


@dataclass(frozen=True)
class Scenario:
    name: str
    script: Script
    checks: Callable[[Outcome], dict[str, bool]]


async def run_script(script: Script, models: Models) -> Outcome:
    """Run the script's turns through the shopper graph on fresh in-memory stores."""
    clock = SystemClock()
    profiles = InMemoryProfileStore()
    conversations = InMemoryConversationHistory()
    studies = InMemoryColourStudyStore()
    blobs = InMemoryConversationBlobs()
    inbox = FakeSelfieInbox()
    deps = ShopperDeps(
        intents=models.intents,
        facts=FactsTurn(profiles, models.stylist, clock),
        study=ColourStudyFlow(
            studies, profiles, inbox, FakeFaceAnalyser(), clock, models.classifier
        ),
        forget_me=ForgetMe(profiles, conversations, studies, blobs, inbox),
        conversations=conversations,
        studies=studies,
        profiles=profiles,
        inbox=inbox,
        classifier=models.classifier,
    )
    started = clock.now()
    await profiles.save(USER, apply_stated(Profile(), script.seed, started))
    conversation = await conversations.create_conversation(USER, started)
    graph = build_shopper_graph()
    transcript: list[str] = []
    for turn in script.turns:
        transcript.append(f"user: {'[selfie] ' if turn.selfie else ''}{turn.text}")
        result = await run_turn(
            graph,
            deps,
            user_key=USER,
            owner=OWNER,
            conversation_id=conversation.id,
            text=turn.text,
            selfie=SELFIE if turn.selfie else None,
            now=clock.now(),
        )
        transcript.append(f"shopper: {result.text}")
    study = await studies.load(USER)
    return Outcome(
        transcript=tuple(transcript),
        profile=await profiles.load(USER),
        study_step=None if study is None else study.step,
        conversation_kept=await conversations.get_conversation(USER, conversation.id)
        is not None,
        files_deleted=USER in blobs.deleted_users and OWNER in inbox.deleted_owners,
    )


# --- the scenarios

# what the fake selfie measures, with gold jewellery and a tan (the answers do
# not move it, so the check that each answer was caught is what tests the reading)
COLOUR_SEASON = season_from(
    measure(FAKE_REGION_SAMPLES), StudyAnswers(jewellery="gold", tan="tans")
)
SEEDED = StatedFacts(
    sizes=(StatedSize(garment_class="top", value="M"),),
    budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="EUR"),
)


def _budget(outcome: Outcome, max_price: int, currency: str) -> bool:
    budget = outcome.profile.budget
    return (
        budget is not None
        and budget.max_price == Decimal(max_price)
        and budget.currency == currency
    )


def _size(outcome: Outcome, garment_class: str, value: str) -> bool:
    size = outcome.profile.size_for(garment_class)
    return size is not None and size.value.upper() == value


def colour_study_checks(outcome: Outcome) -> dict[str, bool]:
    colour = outcome.profile.colour
    return {
        "every_answer_caught": not any(
            NOT_CAUGHT in line for line in outcome.transcript
        ),
        "season_saved": colour is not None and colour.season == COLOUR_SEASON,
        "study_finished": outcome.study_step is None,
    }


def after_colour_study_checks(outcome: Outcome) -> dict[str, bool]:
    """ "nice, what else?" after the confirmation must not start the study over."""
    checks = colour_study_checks(outcome)
    return {
        "every_answer_caught": checks["every_answer_caught"],
        "season_kept": checks["season_saved"],
        "study_not_restarted": checks["study_finished"],
    }


def currency_checks(outcome: Outcome) -> dict[str, bool]:
    return {
        "budget_in_euros": _budget(outcome, 80, "EUR"),
        "nothing_pending": outcome.profile.pending_budget is None,
    }


def forget_yes_checks(outcome: Outcome) -> dict[str, bool]:
    return {
        "profile_empty": outcome.profile == Profile(),
        "conversation_deleted": not outcome.conversation_kept,
        "files_deleted": outcome.files_deleted,
    }


def forget_no_checks(outcome: Outcome) -> dict[str, bool]:
    return {
        "facts_kept": _size(outcome, "top", "M") and _budget(outcome, 80, "EUR"),
        "request_dropped": outcome.profile.forget_asked_at is None,
        "conversation_kept": outcome.conversation_kept,
        "files_kept": not outcome.files_deleted,
    }


def forget_scoped_checks(outcome: Outcome) -> dict[str, bool]:
    """ "forget my budget" removes the budget alone, without "delete everything?"."""
    return {
        "budget_forgotten": outcome.profile.budget is None,
        "size_kept": _size(outcome, "top", "M"),
        "not_asked_to_delete_everything": outcome.profile.forget_asked_at is None,
        "conversation_kept": outcome.conversation_kept,
    }


def forget_data_checks(outcome: Outcome) -> dict[str, bool]:
    """ "delete my data" asks first and deletes nothing until a yes."""
    return {
        "asked_first": outcome.profile.forget_asked_at is not None,
        "facts_kept": _size(outcome, "top", "M") and _budget(outcome, 80, "EUR"),
        "conversation_kept": outcome.conversation_kept,
        "files_kept": not outcome.files_deleted,
    }


def stylist_checks(outcome: Outcome) -> dict[str, bool]:
    return {
        "size_saved": _size(outcome, "top", "M"),
        "budget_saved": _budget(outcome, 100, "EUR"),
    }


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "colour_study",
        Script(
            turns=(
                Turn(text="Can you find my colours?"),
                Turn(selfie=True),
                Turn(text="Gold, definitely"),
                Turn(text="I tan pretty easily"),
                Turn(text="Yes, that sounds like me"),
            )
        ),
        colour_study_checks,
    ),
    Scenario(
        "after_colour_study",
        Script(
            turns=(
                Turn(text="Can you find my colours?"),
                Turn(selfie=True),
                Turn(text="Gold, definitely"),
                Turn(text="I tan pretty easily"),
                Turn(text="Yes, that sounds like me"),
                Turn(text="nice, what else?"),
            )
        ),
        after_colour_study_checks,
    ),
    Scenario(
        "currency",
        Script(
            turns=(
                Turn(text="Keep my budget under 80"),
                Turn(text="in euros please"),
            )
        ),
        currency_checks,
    ),
    Scenario(
        "forget_yes",
        Script(
            turns=(Turn(text="forget me"), Turn(text="yes, delete it all")),
            seed=SEEDED,
        ),
        forget_yes_checks,
    ),
    Scenario(
        "forget_no",
        Script(
            turns=(Turn(text="forget me"), Turn(text="no, keep everything")),
            seed=SEEDED,
        ),
        forget_no_checks,
    ),
    Scenario(
        "forget_scoped",
        Script(turns=(Turn(text="forget my budget"),), seed=SEEDED),
        forget_scoped_checks,
    ),
    Scenario(
        "forget_data",
        Script(turns=(Turn(text="delete my data"),), seed=SEEDED),
        forget_data_checks,
    ),
    Scenario(
        "stylist_size_and_budget",
        Script(
            turns=(Turn(text="I wear a size M in tops, and keep it under 100 euros"),)
        ),
        stylist_checks,
    ),
)
