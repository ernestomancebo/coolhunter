import asyncio
from pathlib import Path

import pytest
from coolhunter_api.application import colour_study
from coolhunter_api.application.facts import ASK_CURRENCY, CURRENCY_ANSWER
from coolhunter_api.application.forget_me import CONFIRM_FORGET
from coolhunter_api.application.ports import ClassifierFailed
from coolhunter_api.domain.profile import Season
from coolhunter_api.entrypoints import intent_eval
from coolhunter_api.testing import ScriptedClassifier

PHRASINGS = (
    Path(intent_eval.__file__).resolve().parents[3] / "evals" / "intent_phrasings.jsonl"
)
SITES = {
    "colour_study.awaiting_selfie",
    "colour_study.q_jewellery",
    "colour_study.q_tan",
    "colour_study.playback",
    "currency",
    "forget",
}
QUESTIONS = {
    "colour_study.awaiting_selfie": colour_study.ASK_SELFIE,
    "colour_study.q_jewellery": colour_study.ASK_JEWELLERY,
    "colour_study.q_tan": colour_study.ASK_TAN,
    "colour_study.playback": colour_study.playback_text(Season.BRIGHT_SPRING, "paper"),
    "currency": ASK_CURRENCY,
    "forget": CONFIRM_FORGET,
}


def rows():
    return intent_eval.load_rows(PHRASINGS)


def test_the_labelled_phrasings_parse_and_are_well_formed():
    loaded = rows()
    assert len(loaded) >= 100
    assert {row.site for row in loaded} == SITES
    for row in loaded:
        if row.intents:
            assert "other" not in row.intents
            assert row.expected is None or row.expected in row.intents
        else:
            assert row.expected is None or isinstance(row.expected, bool)
        assert row.reply.strip()


def test_every_row_asks_the_question_as_it_is_written_now():
    for row in rows():
        assert row.question == QUESTIONS[row.site], row.site


def test_every_row_offers_the_intents_its_step_offers():
    for row in rows():
        step = row.site.removeprefix("colour_study.")
        if row.site.startswith("colour_study."):
            assert row.intents == dict(colour_study.INTENTS[step]), row.site
        else:
            assert row.intents == {}


def test_the_set_carries_the_synonyms_and_the_unsure_confirmations():
    replies = {(r.site, r.reply.lower()) for r in rows()}
    assert ("colour_study.q_tan", "never mind") in replies
    assert ("colour_study.playback", "quit") in replies
    assert ("colour_study.q_jewellery", "skip") in replies
    assert ("colour_study.q_jewellery", "dunno") in replies
    assert ("colour_study.playback", "new selfie") in replies
    assert ("colour_study.playback", "another photo") in replies
    assert ("colour_study.awaiting_selfie", "nope, stop") in replies
    assert any(r.site == "forget" and r.expected is None for r in rows())


def ask_all(sample, classifier):
    async def run():
        return [await intent_eval.ask(row, classifier) for row in sample]

    return asyncio.run(run())


def test_a_choose_row_is_asked_with_its_question_reply_and_intents():
    sample = [r for r in rows() if r.site == "colour_study.q_jewellery"]
    classifier = ScriptedClassifier(choices=["gold"])
    assert ask_all(sample, classifier) == ["gold"] * len(sample)
    assert classifier.calls == [
        ("choose", row.question, row.reply, row.intents) for row in sample
    ]


def test_each_confirm_row_is_asked_with_its_site_instructions():
    sample = [r for r in rows() if r.site in ("currency", "forget")]
    classifier = ScriptedClassifier(confirms=[True])
    assert ask_all(sample, classifier) == [True] * len(sample)
    asked = {(call[0], call[1], call[3]) for call in classifier.calls}
    assert asked == {
        ("confirm", ASK_CURRENCY, CURRENCY_ANSWER),
        ("confirm", CONFIRM_FORGET, None),
    }
    assert intent_eval.INSTRUCTIONS == {"currency": CURRENCY_ANSWER}


def test_a_failed_call_raises_and_its_answer_is_never_right():
    with pytest.raises(ClassifierFailed):
        ask_all(rows()[:1], ScriptedClassifier(error=ClassifierFailed("down")))
    failed = intent_eval.Answer(failed=True)
    assert not failed.is_right(None)
    assert intent_eval.Answer(got=None).is_right(None)
    assert not intent_eval.Answer(got="gold").is_right("silver")


def test_a_failure_is_worded_by_its_type_and_status():
    assert (
        intent_eval.cause({"error_type": "HTTPStatusError", "status": 404})
        == "HTTPStatusError status 404"
    )
    assert intent_eval.cause({"error_type": "TimeoutError", "status": None}) == (
        "TimeoutError"
    )


def test_percentiles_are_nearest_rank():
    assert intent_eval.percentile([], 0.5) is None
    assert intent_eval.percentile([30, 10, 20], 0.5) == 20
    assert intent_eval.percentile(list(range(1, 101)), 0.95) == 95
