import asyncio
import json
from pathlib import Path

import httpx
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


@pytest.fixture(autouse=True)
def no_real_logging(monkeypatch):
    # never bind structlog to pytest's captured stream: it is closed after the test
    monkeypatch.setattr(intent_eval, "configure_logging", lambda *args: None)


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


def test_a_run_scores_each_row_against_the_classifier():
    sample = [r for r in rows() if r.site == "colour_study.q_jewellery"]
    classifier = ScriptedClassifier(choices=["gold"])
    results = asyncio.run(intent_eval.run_rows(sample, classifier, concurrency=2))
    assert [r.row for r in results] == sample
    score = intent_eval.score(results)
    assert score.total == len(sample)
    assert score.correct == sum(r.expected == "gold" for r in sample)


def test_each_confirm_row_is_asked_with_its_site_instructions():
    sample = [r for r in rows() if r.site in ("currency", "forget")]
    classifier = ScriptedClassifier(confirms=[True])
    asyncio.run(intent_eval.run_rows(sample, classifier))
    asked = {(call[1], call[3]) for call in classifier.calls}
    assert asked == {(ASK_CURRENCY, CURRENCY_ANSWER), (CONFIRM_FORGET, None)}
    assert intent_eval.INSTRUCTIONS == {"currency": CURRENCY_ANSWER}


def test_a_failed_call_is_a_wrong_row_not_a_crash():
    sample = rows()[:3]
    classifier = ScriptedClassifier(error=ClassifierFailed("down"))
    results = asyncio.run(intent_eval.run_rows(sample, classifier))
    assert all(r.error and not r.right for r in results)


def decision_transport(cost="0.0001"):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        [question] = body["questions"]
        if question["type"] == "predicate":
            answer = {"type": "predicate", "name": "yes", "probability": 0.95}
        else:
            first = question["choices"][0]["value"]
            answer = {
                "type": "choice",
                "name": "intent",
                "choice": first,
                "confidence": 0.9,
                "probabilities": [{"value": first, "probability": 0.9}],
            }
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "answers": [answer],
                "usage": {},
                "provider_metadata": {"gateway": {"cost": cost}},
            },
        )

    return httpx.MockTransport(handler)


def test_the_script_prints_a_report_per_model_and_site(monkeypatch, capsys):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    http = httpx.AsyncClient(transport=decision_transport())
    code = intent_eval.main(
        ["--model", "m-one", "--model", "m-two", "--site", "currency"], http=http
    )
    out = capsys.readouterr().out
    assert code == 0
    for text in ("m-one", "m-two", "currency", "accuracy", "p50", "p95", "cost"):
        assert text in out
    assert "colour_study.q_tan" not in out
    # the stubbed gateway always says yes: the currency "no" rows are listed as wrong
    assert "expected" in out and "got" in out


def test_the_report_says_why_calls_failed(monkeypatch, capsys):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    code = intent_eval.main(["--model", "m-bad", "--site", "currency"], http=http)
    out = capsys.readouterr().out
    currency = sum(r.site == "currency" for r in rows())
    assert code == 0
    assert f"failures: HTTPStatusError status 404 x{currency}" in out


def test_the_report_counts_each_kind_of_failure_apart():
    sample = rows()[:3]
    results = [intent_eval.Result(row, None, error=True) for row in sample]
    events = [
        {
            "event": "decision_model_failed",
            "error_type": "TimeoutError",
            "status": None,
        },
        {
            "event": "decision_model_failed",
            "error_type": "HTTPStatusError",
            "status": 404,
        },
        {
            "event": "decision_model_failed",
            "error_type": "TimeoutError",
            "status": None,
        },
    ]
    out = intent_eval.report("m", results, events)
    assert "failures: HTTPStatusError status 404 x1, TimeoutError x2" in out


def test_the_script_exits_2_without_a_gateway_credential(monkeypatch, capsys):
    for name in (
        "AI_GATEWAY_API_KEY",
        "COOLHUNTER_AI_GATEWAY_API_KEY",
        "VERCEL_OIDC_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    assert intent_eval.main(["--model", "m-one"]) == 2


def test_an_unknown_site_is_refused():
    with pytest.raises(SystemExit):
        intent_eval.main(["--site", "nowhere"])
