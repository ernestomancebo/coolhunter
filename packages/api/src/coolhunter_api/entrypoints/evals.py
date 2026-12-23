"""Run the shopper's evals with pydantic-evals: `python -m coolhunter_api.entrypoints.evals`.

Three suites, each a pydantic-evals Dataset:

- intent: every labelled reply in evals/intent_phrasings.jsonl, asked of one AI
  Gateway decision model at a time, with no fallback. A case is right when the
  model reads the label; a failed call is wrong, and its cause (error type, HTTP
  status: a 404 is a bad model slug, a TimeoutError a slow model) is kept as the
  case's `failure` attribute. Each case records the `latency_ms` the adapter
  logged and the `cost` the Gateway reported (turn_cost), and its span carries
  that cost as operation.cost for Logfire. Per model it prints the accuracy, overall and
  per site, the rows it got wrong, p50/p95 latency, the total cost and the
  failure causes.
- conversation: the scripted conversations of conversation_eval, run through the
  real shopper graph on in-memory stores with the configured Gateway models
  (Router, Stylist and decision models, with fallback). Each case asserts its
  scenario's checks on what the stores hold, and an LLMJudge, a Gateway chat
  model, grades the replies against RUBRIC. Each case records the `cost` of all
  its turns, Router and Stylist included (turn_cost).

- agent: a draft of a conversational shopper (see agent_eval): every row of
  evals/agent_turns.jsonl is one turn, run --repeat times against each model in
  --agent-model with the draft prompt and stub tools, and checked with
  deterministic assertions. Each model is one Logfire experiment. It is the
  paid benchmark, so `all` leaves it out: ask for it with --suite agent.

    --suite S        intent, conversation, agent or all (intent and conversation; default: all)
    --model M        intent: a decision model to score (repeatable; default: the configured ones)
    --agent-model M  agent: a chat model to score (repeatable; default: agent_eval.DEFAULT_MODELS)
    --repeat K       agent: runs per row (default 3)
    --group G        agent: only the rows of one group
    --case C         agent: only one row
    --site S         intent: only the rows of one site
    --judge-model M  conversation: the judging model (default: JUDGE_MODEL)
    --push           first upload the suites' datasets to Logfire (cases only)

The pydantic-evals reports and a summary print to stdout. With GITHUB_STEP_SUMMARY
set, the summaries are appended to it as markdown; with LOGFIRE_TOKEN set, every
case goes to Logfire too. Needs AI_GATEWAY_API_KEY (or VERCEL_OIDC_TOKEN), and
exits 2 without; needs the `evals` dependency group (`uv run --group evals`).

With --push, each suite's dataset goes to Logfire's hosted datasets first, every
case whatever --site picks, so the runs that follow show as its experiments. Only
the cases go: the evaluators live here, and the judge holds a live Gateway client.
A push replaces the hosted dataset's evaluators (none) and upserts the cases by
name. It needs LOGFIRE_API_KEY, a key with the project:read_datasets and
project:write_datasets scopes, and exits 2 without.
"""

import argparse
import asyncio
import os
import sys
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx
import logfire
import structlog
from langchain_core.language_models.chat_models import BaseChatModel
from logfire.experimental.api_client import DatasetApiError, LogfireAPIClient
from opentelemetry import trace
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_evals import Case, Dataset, increment_eval_metric, set_eval_attribute
from pydantic_evals.evaluators import EvaluatorContext, LLMJudge
from pydantic_evals.reporting import EvaluationReport, ReportCase
from structlog.contextvars import bound_contextvars, merge_contextvars
from structlog.testing import capture_logs

from coolhunter_api.application.ports import IntentClassifier
from coolhunter_api.entrypoints import agent_eval
from coolhunter_api.entrypoints.conversation_eval import (
    SCENARIOS,
    Models,
    Outcome,
    Scenario,
    Script,
    run_script,
)
from coolhunter_api.entrypoints.intent_eval import (
    Answer,
    Ask,
    Row,
    ask,
    cause,
    load_rows,
    number,
    percentile,
)
from coolhunter_api.infrastructure import turn_cost
from coolhunter_api.infrastructure.container import (
    gateway_chats,
    gateway_intent_reader,
    gateway_stylist,
)
from coolhunter_api.infrastructure.gateway_decisions import GatewayIntentClassifier
from coolhunter_api.infrastructure.gateway_llm import (
    ZERO_DATA_RETENTION,
    GatewayCredential,
    GatewayNotConfigured,
)
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

SUITES = ("intent", "conversation", "agent", "all")
CONCURRENCY = 8
JUDGE_MODEL = "anthropic/claude-sonnet-5.5"
RUBRIC = (
    "The output's transcript is a chat between a user and a personal shopper. "
    "Every shopper reply is helpful, answers what the user just said and stays on "
    "that topic, is concise (three short sentences at most), and invents no facts: "
    "it states nothing about the user (sizes, budget, colours, what was deleted) "
    "that the user did not say or the output's profile does not hold. A colour "
    "season read from the user's selfie counts as known. The selfie is deleted as "
    "soon as it is measured, so saying so is not invented. The output's "
    "files_deleted is about something else: the user's stored files, deleted only "
    "after a confirmed 'forget me'; it is false in a conversation without one."
)
_log = structlog.get_logger()

DESCRIPTIONS = {
    "intent": "Replies to the shopper's questions, each labelled with the intent "
    "it answers (evals/intent_phrasings.jsonl), asked of the AI Gateway decision "
    "models.",
    "conversation": "Scripted shopper conversations, run through the real shopper "
    "graph on in-memory stores and checked on what the stores hold.",
    "agent": "Turns for a draft conversational shopper: a profile, hunts and "
    "a conversation, then a message, checked on the tool calls and reply the model "
    "gives (evals/agent_turns.jsonl).",
}

IntentReport = EvaluationReport[Ask, Answer, None]
ConversationReport = EvaluationReport[Script, Outcome, None]
AgentReport = EvaluationReport[agent_eval.AgentCase, agent_eval.Outcome, None]


# --- the intent suite


def intent_dataset(rows: Sequence[Row]) -> Dataset[Ask, Answer, None]:
    cases = [
        Case(
            name=f"{index:03d} {row.site}",
            inputs=Ask.model_validate(row.model_dump(exclude={"expected"})),
            expected_output=Answer(got=row.expected),
        )
        for index, row in enumerate(rows, start=1)
    ]
    return Dataset(name="intent", cases=cases, evaluators=[answered_right])


def answered_right(ctx: EvaluatorContext[Ask, Answer, None]) -> bool:
    expected = ctx.expected_output
    return expected is not None and ctx.output.is_right(expected.got)


def intent_task(
    classifier: IntentClassifier, events: list[dict[str, Any]]
) -> Callable[[Ask], Awaitable[Answer]]:
    """Ask one reply, and record what the adapter logged for it.

    `events` is the list capture_logs fills; each call binds its own id, so the
    events of cases run side by side stay apart.
    """

    async def classify(inputs: Ask) -> Answer:
        call = uuid.uuid4().hex
        set_eval_attribute("site", inputs.site)
        with bound_contextvars(eval_call=call), turn_cost.counting() as spent:
            try:
                answer = Answer(got=await ask(inputs, classifier))
            except Exception:  # noqa: BLE001 - a failed call is a wrong row, not a crash
                answer = Answer(failed=True)
        # the case's cost, on its span the way a chat turn carries it: Logfire's
        # cost views read operation.cost (a decision span's decision.cost is
        # not added up)
        increment_eval_metric("cost", spent())
        trace.get_current_span().set_attribute("operation.cost", spent())
        for event in events:
            if event.get("eval_call") != call:
                continue
            if event.get("event") == "decision_answered":
                increment_eval_metric("latency_ms", number(event.get("latency_ms")))
            elif event.get("event") == "decision_model_failed":
                set_eval_attribute("failure", cause(event))
        return answer

    return classify


async def evaluate_intents(
    classifier: IntentClassifier, model: str, rows: Sequence[Row]
) -> IntentReport:
    with capture_logs(processors=[merge_contextvars]) as events:
        return await intent_dataset(rows).evaluate(
            intent_task(classifier, events),
            name=model,
            task_name="classify",
            max_concurrency=CONCURRENCY,
            progress=False,
        )


def _right(case: ReportCase[Ask, Answer, None]) -> bool:
    expected = case.expected_output
    return expected is not None and case.output.is_right(expected.got)


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}ms"


def _accuracy(right: int, total: int) -> str:
    return f"{right}/{total} = {right / total if total else 0.0:.1%}"


class _Tally:
    """What an intent report adds up to, for the text and the markdown summary."""

    def __init__(self, report: IntentReport) -> None:
        cases = report.cases
        self.total = len(cases) + len(report.failures)
        self.right = sum(_right(case) for case in cases)
        # pydantic-evals keeps no metric that stays 0: a 0ms answer has none
        latencies = [
            number(c.metrics.get("latency_ms")) for c in cases if not c.output.failed
        ]
        self.answered = len(latencies)
        self.p50, self.p95 = percentile(latencies, 0.5), percentile(latencies, 0.95)
        self.cost = sum(number(c.metrics.get("cost")) for c in cases)
        kinds = Counter(
            c.attributes["failure"] for c in cases if "failure" in c.attributes
        )
        kinds.update(f.error_message for f in report.failures)
        self.failures = (
            ", ".join(f"{kind} x{count}" for kind, count in sorted(kinds.items()))
            or "none"
        )
        self.by_site: dict[str, list[ReportCase[Ask, Answer, None]]] = defaultdict(list)
        for case in cases:
            self.by_site[case.inputs.site].append(case)


def _got(answer: Answer) -> str:
    return "error" if answer.failed else repr(answer.got)


def intent_summary(report: IntentReport) -> str:
    tally = _Tally(report)
    lines = [
        f"== {report.name}",
        f"accuracy {_accuracy(tally.right, tally.total)}",
        (
            f"latency p50 {_ms(tally.p50)}  p95 {_ms(tally.p95)}  "
            f"({tally.answered} answered, {tally.total - tally.answered} failed)"
        ),
        f"total cost {tally.cost:.6f}",
        f"failures: {tally.failures}",
    ]
    for site, cases in sorted(tally.by_site.items()):
        lines.append(
            f"-- {site}: accuracy {_accuracy(sum(map(_right, cases)), len(cases))}"
        )
        for case in cases:
            if not _right(case):
                expected = case.expected_output.got if case.expected_output else None
                lines.append(
                    f"   wrong: {case.inputs.reply!r} expected {expected!r} got {_got(case.output)}"
                )
    return "\n".join(lines)


def intent_markdown(report: IntentReport) -> str:
    tally = _Tally(report)
    lines = [
        f"### Intent: `{report.name}`",
        "",
        (
            f"Accuracy {_accuracy(tally.right, tally.total)}, latency p50 "
            f"{_ms(tally.p50)} p95 {_ms(tally.p95)}, total cost {tally.cost:.6f}, "
            f"failures: {tally.failures}."
        ),
        "",
        "| site | accuracy | wrong |",
        "| --- | --- | --- |",
    ]
    for site, cases in sorted(tally.by_site.items()):
        right = sum(map(_right, cases))
        lines.append(
            f"| {site} | {_accuracy(right, len(cases))} | {len(cases) - right} |"
        )
    return "\n".join(lines)


# --- the conversation suite


def _scenario(name: str | None) -> Scenario:
    return next(scenario for scenario in SCENARIOS if scenario.name == name)


def state_as_expected(ctx: EvaluatorContext[Script, Outcome, None]) -> dict[str, bool]:
    """The case's scenario checks, each its own assertion."""
    return _scenario(ctx.name).checks(ctx.output)


def conversation_dataset(
    judge: LLMJudge | None, scenarios: Sequence[Scenario] = SCENARIOS
) -> Dataset[Script, Outcome, None]:
    cases = [Case(name=s.name, inputs=s.script) for s in scenarios]
    evaluators: list[Any] = [state_as_expected]
    if judge is not None:
        evaluators.append(judge)
    return Dataset(name="conversation", cases=cases, evaluators=evaluators)


async def evaluate_conversations(
    models: Models,
    judge: LLMJudge | None,
    scenarios: Sequence[Scenario] = SCENARIOS,
) -> ConversationReport:
    async def converse(script: Script) -> Outcome:
        # every turn's cost, Router and Stylist included; each turn span already
        # carries its own as operation.cost, so the case span does not
        with turn_cost.counting() as spent:
            outcome = await run_script(script, models)
        increment_eval_metric("cost", spent())
        return outcome

    return await conversation_dataset(judge, scenarios).evaluate(
        converse,
        name="conversation",
        max_concurrency=CONCURRENCY,
        progress=False,
    )


def gateway_models(settings: Settings, http: httpx.AsyncClient | None) -> Models:
    """The shopper's model-backed ports, as deployed. Raises GatewayNotConfigured."""
    chats = gateway_chats(settings)
    return Models(
        intents=gateway_intent_reader(settings, chats),
        stylist=gateway_stylist(settings, chats),
        classifier=GatewayIntentClassifier.from_settings(settings, http=http),
    )


def gateway_judge(settings: Settings, model: str) -> LLMJudge:
    """An LLMJudge on AI Gateway's OpenAI-compatible endpoint. Raises GatewayNotConfigured."""
    key = settings.gateway_api_key
    credential = GatewayCredential(key.get_secret_value() if key else None)()
    provider = OpenAIProvider(
        base_url=str(settings.gateway_base_url), api_key=credential
    )
    return LLMJudge(
        rubric=RUBRIC,
        model=OpenAIChatModel(model, provider=provider),
        include_input=True,
        model_settings={"extra_body": dict(ZERO_DATA_RETENTION)},
    )


# --- the agent suite


def behaved(
    ctx: EvaluatorContext[agent_eval.AgentCase, agent_eval.Outcome, None],
) -> dict[str, bool]:
    """The row's assertions, each its own; a failed call is one failed assertion."""
    return agent_eval.score(ctx.inputs, ctx.output, agent_eval.AgentPolicy())


def agent_dataset(
    cases: Sequence[agent_eval.AgentCase],
) -> Dataset[agent_eval.AgentCase, agent_eval.Outcome, None]:
    return Dataset(
        name="agent",
        cases=[Case(name=case.name, inputs=case) for case in cases],
        evaluators=[behaved],
    )


def agent_task(
    chat: BaseChatModel, prompt: str
) -> Callable[[agent_eval.AgentCase], Awaitable[agent_eval.Outcome]]:
    async def converse(case: agent_eval.AgentCase) -> agent_eval.Outcome:
        set_eval_attribute("group", case.group)
        started = time.perf_counter()
        with turn_cost.counting() as spent:
            outcome = await agent_eval.answer(chat, case, prompt=prompt)
        # the turn's own time, not the wait for a free slot in max_concurrency
        increment_eval_metric("latency_ms", (time.perf_counter() - started) * 1000)
        increment_eval_metric("input_tokens", outcome.input_tokens)
        increment_eval_metric("output_tokens", outcome.output_tokens)
        increment_eval_metric("cost", spent())
        if outcome.failure is not None:
            set_eval_attribute("failure", outcome.failure)
        # Logfire prices a case from operation.cost on its span, as for the intent suite
        trace.get_current_span().set_attribute("operation.cost", spent())
        return outcome

    return converse


async def evaluate_agent(
    chat: BaseChatModel,
    model: str,
    cases: Sequence[agent_eval.AgentCase],
    prompt: str,
    repeat: int,
) -> AgentReport:
    return await agent_dataset(cases).evaluate(
        agent_task(chat, prompt),
        name=model,
        task_name="converse",
        max_concurrency=CONCURRENCY,
        progress=False,
        repeat=repeat,
        metadata={"model": model, "repeat": repeat},
    )


def agent_runs(report: AgentReport) -> list[agent_eval.Run]:
    """The report's cases as the runs agent_eval's summary reads."""
    runs = [
        agent_eval.Run(
            case=case.inputs,
            index=position,
            reply=case.output.reply,
            calls=case.output.calls,
            verdicts={
                name: bool(result.value) for name, result in case.assertions.items()
            },
            failure=case.output.failure,
            latency_ms=number(case.metrics.get("latency_ms")),
            input_tokens=case.output.input_tokens,
            output_tokens=case.output.output_tokens,
        )
        for position, case in enumerate(report.cases, start=1)
    ]
    runs += [
        agent_eval.Run(case=failure.inputs, index=0, failure=failure.error_message)
        for failure in report.failures
    ]
    return runs


def agent_markdown(model: str, text: str) -> str:
    return f"### Agent: `{model}`\n\n```\n{text}\n```"


def _verdicts(case: ReportCase[Script, Outcome, None]) -> tuple[int, list[str]]:
    """How many assertions passed, and the failed ones with their reasons."""
    failed = [
        name if result.reason is None else f"{name} ({result.reason})"
        for name, result in case.assertions.items()
        if not result.value
    ]
    failed += [f"{f.name} errored: {f.error_message}" for f in case.evaluator_failures]
    return len(case.assertions) - sum(
        not r.value for r in case.assertions.values()
    ), failed


def conversation_summary(report: ConversationReport) -> str:
    lines = [f"== {report.name}"]
    for case in report.cases:
        passed, failed = _verdicts(case)
        verdict = "pass" if not failed else "FAIL"
        lines.append(
            f"-- {case.name}: {verdict}, {passed}/{len(case.assertions)} checks"
        )
        lines += [f"   failed: {line}" for line in failed]
    for failure in report.failures:
        lines.append(f"-- {failure.name}: ERROR {failure.error_message}")
    return "\n".join(lines)


def conversation_markdown(report: ConversationReport) -> str:
    lines = [
        "### Conversations",
        "",
        "| scenario | result | failed |",
        "| --- | --- | --- |",
    ]
    for case in report.cases:
        passed, failed = _verdicts(case)
        result = f"{passed}/{len(case.assertions)}"
        lines.append(f"| {case.name} | {result} | {'; '.join(failed) or '-'} |")
    for failure in report.failures:
        lines.append(f"| {failure.name} | error | {failure.error_message} |")
    return "\n".join(lines)


# --- the script


def hosted_datasets(suite: str, rows: Sequence[Row]) -> list[Dataset[Any, Any, None]]:
    """The suite's datasets as Logfire hosts them: typed, cases only."""
    hosted: list[Dataset[Any, Any, None]] = []
    if suite in ("intent", "all"):
        intent = intent_dataset(rows)
        hosted.append(Dataset[Ask, Answer, None](name=intent.name, cases=intent.cases))
    if suite in ("conversation", "all"):
        conversation = conversation_dataset(judge=None)
        hosted.append(
            Dataset[Script, Outcome, None](
                name=conversation.name, cases=conversation.cases
            )
        )
    if suite == "agent":
        agent = agent_dataset(agent_eval.load_cases())
        hosted.append(
            Dataset[agent_eval.AgentCase, agent_eval.Outcome, None](
                name=agent.name, cases=agent.cases
            )
        )
    return hosted


def push_datasets(suite: str, rows: Sequence[Row], api_key: str) -> None:
    with LogfireAPIClient(api_key=api_key) as client:
        for dataset in hosted_datasets(suite, rows):
            client.push_dataset(dataset, description=DESCRIPTIONS[dataset.name])
            _log.info("dataset_pushed", dataset=dataset.name, cases=len(dataset.cases))


def observe() -> None:
    """Send every case to Logfire when LOGFIRE_TOKEN is set; print nothing of its own.

    The runs report under VERCEL_ENV as their environment, local-eval by default,
    so they stay apart from the shopper's own local traffic.
    """
    logfire.configure(
        send_to_logfire="if-token-present",
        service_name="coolhunter-evals",
        environment=os.environ.get("VERCEL_ENV", "local-eval"),
        console=False,
    )


async def _run(
    args: argparse.Namespace,
    settings: Settings,
    rows: Sequence[Row],
    http: httpx.AsyncClient | None,
) -> list[tuple[str, str]]:
    """Each report as (text, markdown)."""
    sections: list[tuple[str, str]] = []
    if args.suite in ("intent", "all"):
        for model in args.model or settings.decision_models:
            classifier = GatewayIntentClassifier.from_settings(
                settings.model_copy(update={"decision_models": (model,)}), http=http
            )
            report = await evaluate_intents(classifier, model, rows)
            text = f"{report.render(include_averages=True)}\n{intent_summary(report)}"
            sections.append((text, intent_markdown(report)))
    if args.suite in ("conversation", "all"):
        models = gateway_models(settings, http)
        judge = gateway_judge(settings, args.judge_model)
        report = await evaluate_conversations(models, judge)
        text = f"{report.render(include_reasons=True)}\n{conversation_summary(report)}"
        sections.append((text, conversation_markdown(report)))
    if args.suite == "agent":
        sections += await _run_agent(args, settings)
    return sections


async def _run_agent(
    args: argparse.Namespace, settings: Settings
) -> list[tuple[str, str]]:
    """One Logfire experiment per model, then the models side by side."""
    cases = agent_eval.select(agent_eval.load_cases(), args.group, args.case)
    if args.fragrance_tools:
        cases = agent_eval.with_fragrance_tools(cases)
    prompt = agent_eval.load_prompt()
    sections: list[tuple[str, str]] = []
    runs_by_model: dict[str, list[agent_eval.Run]] = {}
    for model in args.agent_model or agent_eval.DEFAULT_MODELS:
        chat: BaseChatModel = agent_eval.gateway_chat(settings, model)
        # a run with the fragrance tools is its own experiment, never mixed with the
        # model's baseline
        label = f"{model}+fragrance-tools" if args.fragrance_tools else model
        report = await evaluate_agent(chat, label, cases, prompt, args.repeat)
        runs_by_model[label] = agent_runs(report)
        text = agent_eval.summary(label, runs_by_model[label], args.repeat)
        sections.append((text, agent_markdown(label, text)))
    table = agent_eval.comparison(runs_by_model, args.repeat)
    sections.append((table, table))
    return sections


def main(
    argv: Sequence[str] | None = None, *, http: httpx.AsyncClient | None = None
) -> int:
    rows = load_rows()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--suite", choices=SUITES, default="all")
    parser.add_argument(
        "--model",
        action="append",
        help="intent: a decision model to score (repeatable)",
    )
    parser.add_argument(
        "--site",
        choices=sorted({row.site for row in rows}),
        help="intent: only the rows of this site",
    )
    parser.add_argument(
        "--judge-model", default=JUDGE_MODEL, help="conversation: the judging model"
    )
    agent_cases = agent_eval.load_cases()
    parser.add_argument(
        "--agent-model",
        action="append",
        help="agent: a chat model to score (repeatable)",
    )
    parser.add_argument("--repeat", type=int, default=agent_eval.DEFAULT_REPEAT)
    parser.add_argument(
        "--group",
        choices=sorted({case.group for case in agent_cases}),
        help="agent: only the rows of this group",
    )
    parser.add_argument(
        "--fragrance-tools",
        action="store_true",
        help="agent: give every selected row the fragrance tools and rules, as the "
        "shopper has them with COOLHUNTER_FRAGRANCE_TOOLS_ENABLED on",
    )
    parser.add_argument(
        "--case",
        choices=sorted(case.name for case in agent_cases),
        help="agent: only this row",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="first upload the suites' datasets to Logfire (needs LOGFIRE_API_KEY)",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    every_row = rows
    if args.site:
        rows = [row for row in rows if row.site == args.site]
    settings = Settings()
    # the intent report reads the adapter's info events, whatever the configured level
    configure_logging("info", sys.stderr)
    observe()
    if args.push:
        key = settings.logfire_api_key
        if key is None:
            _log.error(
                "logfire_datasets_not_configured",
                detail="set LOGFIRE_API_KEY to a key with the datasets scopes",
            )
            return 2
        try:
            push_datasets(args.suite, every_row, key.get_secret_value())
        except DatasetApiError as refused:
            # the status only: the detail can echo the request
            _log.error("dataset_push_refused", status=refused.status_code)
            return 2
    try:
        sections = asyncio.run(_run(args, settings, rows, http))
    except GatewayNotConfigured as missing:
        _log.error("gateway_not_configured", detail=str(missing))
        return 2
    print("\n\n".join(text for text, _ in sections))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write("\n\n".join(markdown for _, markdown in sections) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
