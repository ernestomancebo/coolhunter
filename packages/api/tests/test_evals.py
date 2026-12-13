import asyncio
import itertools
import json
from decimal import Decimal

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

# the evals run only with the `evals` dependency group (uv sync --group evals)
pytest.importorskip("pydantic_evals")

from coolhunter_api.application.ports import (
    ClassifierFailed,
    Intent,
    StatedBudget,
    StatedFacts,
    StatedSize,
)
from coolhunter_api.entrypoints import agent_eval, conversation_eval, evals, intent_eval
from coolhunter_api.entrypoints.conversation_eval import SCENARIOS, Models
from coolhunter_api.infrastructure import turn_cost
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    ScriptedClassifier,
    ScriptedIntentReader,
    ScriptedStylist,
)
from pydantic_evals.evaluators import LLMJudge

CREDENTIALS = (
    "AI_GATEWAY_API_KEY",
    "COOLHUNTER_AI_GATEWAY_API_KEY",
    "VERCEL_OIDC_TOKEN",
)


# the real one, before the fixture below swaps it out
REAL_OBSERVE = evals.observe


@pytest.fixture
def traced():
    """An SDK tracer provider, as Logfire installs in a real run: pydantic-evals
    reads each case's cost from its decision spans. It exports nothing."""
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(TracerProvider())


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    # never bind structlog to pytest's captured stream (it is closed after the
    # test), and never configure Logfire from a test
    monkeypatch.setattr(evals, "configure_logging", lambda *args: None)
    monkeypatch.setattr(evals, "observe", lambda: None)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def rows():
    return intent_eval.load_rows()


def decision_transport(cost="0.0001"):
    """A Gateway that answers yes to every predicate and the first choice to every choice."""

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


def test_the_intent_dataset_has_one_case_per_labelled_row():
    loaded = rows()
    dataset = evals.intent_dataset(loaded)
    assert len(dataset.cases) == len(loaded)
    for case, row in zip(dataset.cases, loaded, strict=True):
        assert case.inputs.reply == row.reply and case.inputs.site == row.site
        assert case.inputs.intents == row.intents
        assert case.expected_output == intent_eval.Answer(got=row.expected)


def test_a_run_scores_each_row_against_the_classifier():
    sample = [r for r in rows() if r.site == "colour_study.q_jewellery"]
    classifier = ScriptedClassifier(choices=["gold"])
    report = asyncio.run(evals.evaluate_intents(classifier, "m", sample))
    right = sum(r.expected == "gold" for r in sample)
    assert len(report.cases) == len(sample) and not report.failures
    assert sum(c.assertions["answered_right"].value for c in report.cases) == right
    assert f"accuracy {right}/{len(sample)}" in evals.intent_summary(report)


def test_a_failed_call_is_a_wrong_case_not_a_crash():
    sample = [r for r in rows() if r.site == "forget" and r.expected is None]
    classifier = ScriptedClassifier(error=ClassifierFailed("down"))
    report = asyncio.run(evals.evaluate_intents(classifier, "m", sample))
    assert sample and not report.failures
    assert not any(c.assertions["answered_right"].value for c in report.cases)
    assert "got error" in evals.intent_summary(report)


def gateway_classifier(transport):
    settings = Settings(gateway_api_key="test-key", decision_models=("m-one",))
    return evals.GatewayIntentClassifier.from_settings(
        settings, http=httpx.AsyncClient(transport=transport)
    )


class _CaseSpans:
    """Stands in for opentelemetry.trace in evals: records what lands on each case's span."""

    def __init__(self):
        self.costs: list[float] = []

    def get_current_span(self):
        spans = self

        class _Span:
            def set_attribute(self, name, value):
                assert name == "operation.cost"
                spans.costs.append(value)

        return _Span()


def test_each_case_span_carries_its_cost_for_logfire(monkeypatch, traced):
    spans = _CaseSpans()
    monkeypatch.setattr(evals, "trace", spans)
    sample = [r for r in rows() if r.site == "currency"]
    classifier = gateway_classifier(decision_transport(cost="0.0002"))

    asyncio.run(evals.evaluate_intents(classifier, "m-one", sample))

    assert spans.costs == [pytest.approx(0.0002)] * len(sample)


def test_each_case_records_its_latency_cost_and_site(traced):
    # counted once: from the decision span, not again from the log
    sample = [r for r in rows() if r.site == "currency"]
    classifier = gateway_classifier(decision_transport(cost="0.0002"))
    report = asyncio.run(evals.evaluate_intents(classifier, "m-one", sample))
    for case in report.cases:
        assert case.metrics["cost"] == pytest.approx(0.0002)
        # a stubbed answer may take 0ms, which pydantic-evals keeps no metric for
        assert case.metrics.get("latency_ms", 0) >= 0
        assert case.attributes["site"] == "currency"
        assert "failure" not in case.attributes
    summary = evals.intent_summary(report)
    assert f"({len(sample)} answered, 0 failed)" in summary
    assert f"total cost {0.0002 * len(sample):.6f}" in summary


def test_each_failed_case_records_why():
    sample = [r for r in rows() if r.site == "currency"]
    classifier = gateway_classifier(httpx.MockTransport(lambda r: httpx.Response(404)))
    report = asyncio.run(evals.evaluate_intents(classifier, "m-bad", sample))
    assert {c.attributes["failure"] for c in report.cases} == {
        "HTTPStatusError status 404"
    }
    summary = evals.intent_summary(report)
    assert f"failures: HTTPStatusError status 404 x{len(sample)}" in summary
    assert "latency p50 n/a" in summary


def test_the_script_prints_a_report_per_model_and_site(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    http = httpx.AsyncClient(transport=decision_transport())
    code = evals.main(
        [
            "--suite",
            "intent",
            "--model",
            "m-one",
            "--model",
            "m-two",
            "--site",
            "currency",
        ],
        http=http,
    )
    out = capsys.readouterr().out
    assert code == 0
    for text in ("m-one", "m-two", "currency", "accuracy", "p50", "p95", "cost"):
        assert text in out
    assert "colour_study.q_tan" not in out
    # the stubbed gateway always says yes: the currency "no" rows are listed as wrong
    assert "wrong:" in out and "expected False got True" in out
    markdown = summary.read_text()
    assert "### Intent: `m-one`" in markdown and "### Intent: `m-two`" in markdown
    assert "| currency |" in markdown


def hosted_types(dataset):
    """The input and output types Logfire reads to build the hosted schemas."""
    from logfire.experimental.api_client import _get_dataset_type_args

    return _get_dataset_type_args(dataset)[:2]


class _HostedDatasets:
    """Stands in for Logfire's LogfireAPIClient: records what is pushed."""

    def __init__(self):
        self.keys: list[str] = []
        self.pushed: list = []

    def __call__(self, *, api_key):
        self.keys.append(api_key)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def push_dataset(self, dataset, *, description):
        assert description
        self.pushed.append(dataset)
        return {"name": dataset.name}


@pytest.fixture
def hosted(monkeypatch):
    fake = _HostedDatasets()
    monkeypatch.setattr(evals, "LogfireAPIClient", fake)
    return fake


def test_push_uploads_each_suite_dataset_then_runs_it(monkeypatch, hosted):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    monkeypatch.setenv("LOGFIRE_API_KEY", "pylf_v1_us_datasets")
    http = httpx.AsyncClient(transport=decision_transport())

    code = evals.main(
        ["--push", "--suite", "intent", "--model", "m-one", "--site", "currency"],
        http=http,
    )

    assert code == 0
    assert hosted.keys == ["pylf_v1_us_datasets"]
    [intent] = hosted.pushed
    assert intent.name == "intent"
    # every labelled row, whatever --site picks for the run
    assert len(intent.cases) == len(rows())
    # the cases only: the evaluators live in code, and the judge holds a live client
    assert intent.evaluators == []
    assert hosted_types(intent) == (intent_eval.Ask, intent_eval.Answer)


def test_push_uploads_the_conversation_scripts(monkeypatch, hosted):
    monkeypatch.setenv("LOGFIRE_API_KEY", "pylf_v1_us_datasets")
    for name in CREDENTIALS:
        monkeypatch.delenv(name, raising=False)

    # no Gateway credential: the datasets are pushed, the run itself exits 2
    assert evals.main(["--push", "--suite", "conversation"]) == 2

    [conversation] = hosted.pushed
    assert conversation.name == "conversation"
    assert [c.name for c in conversation.cases] == [s.name for s in SCENARIOS]
    assert conversation.evaluators == []
    assert hosted_types(conversation) == (
        conversation_eval.Script,
        conversation_eval.Outcome,
    )


def test_push_exits_2_without_a_datasets_key(monkeypatch, hosted):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    monkeypatch.delenv("LOGFIRE_API_KEY", raising=False)
    monkeypatch.delenv("COOLHUNTER_LOGFIRE_API_KEY", raising=False)

    assert evals.main(["--push", "--suite", "intent"]) == 2
    assert hosted.pushed == []


@pytest.mark.parametrize("suite", ["intent", "conversation", "agent", "all"])
def test_the_script_exits_2_without_a_gateway_credential(monkeypatch, suite):
    for name in CREDENTIALS:
        monkeypatch.delenv(name, raising=False)
    assert evals.main(["--suite", suite, "--model", "m-one"]) == 2


# --- the agent suite


class Chat(GenericFakeChatModel):
    """A chat model that replies from a script and takes tools without using them."""

    def bind_tools(self, tools, **kwargs):
        return self


def chatting(*replies: str) -> Chat:
    return Chat(messages=iter([AIMessage(text) for text in replies]))


def agent_cases(*names: str):
    wanted = set(names)
    return [row for row in agent_eval.load_cases() if row.name in wanted]


def test_an_agent_experiment_is_named_for_its_model_and_repeats_each_row():
    rows = agent_cases("hello_from_scratch", "ack_ok_after_size")
    model = Chat(
        messages=itertools.cycle([AIMessage("Hi! What are you shopping for?")])
    )
    report = asyncio.run(
        evals.evaluate_agent(model, "m-one", rows, "You are Coolhunter.", repeat=3)
    )
    assert report.name == "m-one"
    assert len(report.cases) == 6
    assert not report.failures
    assert {case.inputs.name for case in report.cases} == {r.name for r in rows}


def test_an_agent_case_carries_its_checks_as_assertions_and_its_group():
    rows = agent_cases("hello_from_scratch")
    report = asyncio.run(
        evals.evaluate_agent(
            chatting("Hi! What are you shopping for?"),
            "m-one",
            rows,
            "You are Coolhunter.",
            repeat=1,
        )
    )
    (case,) = report.cases
    assert case.attributes["group"] == rows[0].group
    assert case.assertions
    assert all(result.value for result in case.assertions.values())
    assert case.output.reply == "Hi! What are you shopping for?"


def test_an_agent_case_records_the_cost_the_gateway_reported(traced):
    class Pricey(Chat):
        async def _agenerate(self, *args, **kwargs):
            turn_cost.add(0.25)
            return await super()._agenerate(*args, **kwargs)

    rows = agent_cases("hello_from_scratch")
    report = asyncio.run(
        evals.evaluate_agent(
            Pricey(messages=iter([AIMessage("Hi! What are you shopping for?")])),
            "m-one",
            rows,
            "p",
            repeat=1,
        )
    )
    (case,) = report.cases
    assert case.metrics["cost"] == pytest.approx(0.25)


def test_an_agent_case_records_the_time_its_turn_took(traced):
    class Slow(Chat):
        async def _agenerate(self, *args, **kwargs):
            await asyncio.sleep(0.05)
            return await super()._agenerate(*args, **kwargs)

    rows = agent_cases("hello_from_scratch")
    report = asyncio.run(
        evals.evaluate_agent(
            Slow(messages=iter([AIMessage("Hi! What are you shopping for?")])),
            "m-one",
            rows,
            "p",
            repeat=1,
        )
    )
    (case,) = report.cases
    assert case.metrics["latency_ms"] >= 50
    (run,) = evals.agent_runs(report)
    assert run.latency_ms == case.metrics["latency_ms"]


def test_a_failed_model_call_is_one_failed_assertion_on_the_case():
    class Failing(Chat):
        async def _agenerate(self, *args, **kwargs):
            raise TimeoutError

    rows = agent_cases("hello_from_scratch")
    report = asyncio.run(
        evals.evaluate_agent(Failing(messages=iter([])), "m-one", rows, "p", repeat=1)
    )
    (case,) = report.cases
    assert case.output.failure == "TimeoutError"
    assert case.attributes["failure"] == "TimeoutError"
    assert case.assertions["answered"].value is False


def test_the_agent_report_reads_back_as_runs_the_summary_understands():
    rows = agent_cases("hello_from_scratch", "ack_ok_after_size")
    model = Chat(
        messages=itertools.cycle([AIMessage("Hi! What are you shopping for?")])
    )
    report = asyncio.run(evals.evaluate_agent(model, "m-one", rows, "p", repeat=2))
    runs = evals.agent_runs(report)
    assert len(runs) == 4
    text = agent_eval.summary("m-one", runs, 2)
    assert "runs passed:" in text
    assert "cost" not in text
    table = agent_eval.comparison({"m-one": runs}, 2)
    assert "| m-one |" in table


def test_the_agent_dataset_is_hosted_only_when_asked_for_by_name():
    names = lambda suite: {d.name for d in evals.hosted_datasets(suite, rows())}
    assert names("agent") == {"agent"}
    assert "agent" not in names("all")
    (dataset,) = evals.hosted_datasets("agent", rows())
    assert len(dataset.cases) == len(agent_eval.load_cases())


def test_the_agent_suite_scores_each_model_then_compares_them(monkeypatch, capsys):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-key")
    models = []

    def build(settings, name):
        models.append(name)
        return Chat(
            messages=itertools.cycle([AIMessage("Hi! What are you shopping for?")])
        )

    monkeypatch.setattr(agent_eval, "gateway_chat", build)
    code = evals.main(
        [
            "--suite",
            "agent",
            "--agent-model",
            "m-one",
            "--agent-model",
            "m-two",
            "--case",
            "hello_from_scratch",
            "--repeat",
            "2",
        ]
    )
    assert code == 0
    assert models == ["m-one", "m-two"]
    out = capsys.readouterr().out
    assert "m-one" in out and "m-two" in out
    assert "| model |" in out


def test_a_repeat_below_one_is_refused():
    with pytest.raises(SystemExit):
        evals.main(["--suite", "agent", "--repeat", "0"])


def test_an_unknown_site_or_suite_is_refused():
    with pytest.raises(SystemExit):
        evals.main(["--site", "nowhere"])
    with pytest.raises(SystemExit):
        evals.main(["--suite", "nothing"])


STYLIST = next(s for s in SCENARIOS if s.name == "stylist_size_and_budget")
SIZE_AND_BUDGET = Intent(
    kind="profile",
    facts=StatedFacts(
        sizes=(StatedSize(garment_class="top", value="M"),),
        budget=StatedBudget(kind="max_price", max_price=Decimal(100), currency="EUR"),
    ),
)


def stylist_models(intent):
    return Models(
        ScriptedIntentReader([intent]), ScriptedStylist(), ScriptedClassifier()
    )


def test_the_conversation_dataset_has_one_case_per_scenario():
    dataset = evals.conversation_dataset(judge=None)
    assert [c.name for c in dataset.cases] == [s.name for s in SCENARIOS]
    assert [c.inputs for c in dataset.cases] == [s.script for s in SCENARIOS]


def test_a_conversation_passes_its_checks_when_the_shopper_does_it():
    report = asyncio.run(
        evals.evaluate_conversations(
            stylist_models(SIZE_AND_BUDGET), None, scenarios=[STYLIST]
        )
    )
    [case] = report.cases
    assert {name: r.value for name, r in case.assertions.items()} == {
        "size_saved": True,
        "budget_saved": True,
    }
    assert "-- stylist_size_and_budget: pass, 2/2 checks" in evals.conversation_summary(
        report
    )
    assert "| stylist_size_and_budget | 2/2 | - |" in evals.conversation_markdown(
        report
    )


class _CostlyReader(ScriptedIntentReader):
    """A Router whose every read costs what a Gateway chat completion reports."""

    async def read(self, text, context):
        turn_cost.add(0.003)
        return await super().read(text, context)


def test_a_conversation_records_what_its_turns_cost(traced):
    models = Models(
        _CostlyReader([SIZE_AND_BUDGET]), ScriptedStylist(), ScriptedClassifier()
    )
    report = asyncio.run(
        evals.evaluate_conversations(models, None, scenarios=[STYLIST])
    )
    [case] = report.cases
    assert case.metrics["cost"] == pytest.approx(0.003)


def test_a_conversation_fails_its_checks_when_nothing_is_saved():
    report = asyncio.run(
        evals.evaluate_conversations(
            stylist_models(Intent(kind="profile")), None, scenarios=[STYLIST]
        )
    )
    summary = evals.conversation_summary(report)
    assert "-- stylist_size_and_budget: FAIL, 0/2 checks" in summary
    assert "failed: size_saved" in summary and "failed: budget_saved" in summary


def test_a_conversation_that_raises_is_reported_as_an_error():
    broken = Models(
        ScriptedIntentReader([SIZE_AND_BUDGET]),
        ScriptedStylist(error=RuntimeError("gateway down")),
        ScriptedClassifier(),
    )
    report = asyncio.run(
        evals.evaluate_conversations(broken, None, scenarios=[STYLIST])
    )
    assert "-- stylist_size_and_budget: ERROR" in evals.conversation_summary(report)
    assert "| stylist_size_and_budget | error |" in evals.conversation_markdown(report)


def test_the_judge_is_a_gateway_model_with_the_rubric():
    settings = Settings(gateway_api_key="test-key")
    judge = evals.gateway_judge(settings, "openai/some-judge")
    assert isinstance(judge, LLMJudge)
    assert judge.rubric == evals.RUBRIC and judge.include_input
    assert judge.model.model_name == "openai/some-judge"
    assert str(judge.model.base_url).startswith(str(settings.gateway_base_url))
    assert judge.model_settings == {"extra_body": dict(evals.ZERO_DATA_RETENTION)}


@pytest.mark.parametrize(
    ("environ", "expected"),
    [({}, "local-eval"), ({"VERCEL_ENV": "preview"}, "preview")],
)
def test_the_evals_report_to_logfire_under_their_environment(
    monkeypatch, environ, expected
):
    seen: dict = {}
    monkeypatch.setattr(evals.logfire, "configure", lambda **kw: seen.update(kw))
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)

    REAL_OBSERVE()

    assert seen["environment"] == expected
    assert seen["service_name"] == "coolhunter-evals"


def test_the_rubric_says_files_deleted_is_not_about_the_selfie():
    # the judge read files_deleted=false as "the selfie was not deleted" and
    # marked the colour study down for every model
    assert "files_deleted is about something else" in evals.RUBRIC
    assert "selfie is deleted as soon as it is measured" in evals.RUBRIC
