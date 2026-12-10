"""Score the decision models on the labelled replies: `python -m coolhunter_api.entrypoints.intent_eval`.

Runs every row of evals/intent_phrasings.jsonl through a GatewayIntentClassifier
built for one model alone (no fallback), and prints per model and per site the
accuracy, the rows it got wrong, p50/p95 latency, the total cost and why calls
failed. Latency and cost come from the adapter's `decision_answered` log events;
the failures, counted by error type and HTTP status (a 404 is a bad model slug, a
TimeoutError a slow model), from its `decision_model_failed` events. A call that
fails counts as wrong. Needs AI_GATEWAY_API_KEY (or a Vercel OIDC token); exits 2 without.

    --model M   a model to score (repeatable; default: the configured decision models)
    --site S    only the rows of one site
"""

import argparse
import asyncio
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import structlog
from pydantic import BaseModel, ConfigDict
from structlog.testing import capture_logs

from coolhunter_api.application.facts import CURRENCY_ANSWER
from coolhunter_api.application.ports import IntentClassifier
from coolhunter_api.infrastructure.gateway_decisions import GatewayIntentClassifier
from coolhunter_api.infrastructure.gateway_llm import GatewayNotConfigured
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

PHRASINGS = Path(__file__).resolve().parents[3] / "evals" / "intent_phrasings.jsonl"
CONCURRENCY = 8
# the instructions a confirm site asks with, as its call site does; others ask for a yes
INSTRUCTIONS = {"currency": CURRENCY_ANSWER}
_log = structlog.get_logger()


class Row(BaseModel):
    """One labelled reply: choose rows have intents, confirm rows have none."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    site: str
    question: str
    intents: dict[str, str]
    reply: str
    expected: str | bool | None


@dataclass(frozen=True)
class Result:
    row: Row
    got: str | bool | None
    error: bool = False

    @property
    def right(self) -> bool:
        return not self.error and self.got == self.row.expected


@dataclass(frozen=True)
class Score:
    total: int
    correct: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0


def load_rows(path: Path = PHRASINGS) -> list[Row]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Row.model_validate(json.loads(line)) for line in lines if line.strip()]


async def run_rows(
    rows: Sequence[Row], classifier: IntentClassifier, *, concurrency: int = CONCURRENCY
) -> list[Result]:
    gate = asyncio.Semaphore(concurrency)

    async def one(row: Row) -> Result:
        async with gate:
            try:
                if row.intents:
                    got = await classifier.choose(row.question, row.reply, row.intents)
                else:
                    got = await classifier.confirm(
                        row.question,
                        row.reply,
                        instructions=INSTRUCTIONS.get(row.site),
                    )
            except Exception:  # noqa: BLE001 - a failed call is a wrong row, not a crash
                return Result(row, None, error=True)
            return Result(row, got)

    return list(await asyncio.gather(*(one(row) for row in rows)))


def score(results: Sequence[Result]) -> Score:
    return Score(len(results), sum(result.right for result in results))


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def _number(value: Any) -> float:
    try:
        return float(value)
    except TypeError, ValueError:
        return 0.0


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}ms"


def _failures(events: Sequence[dict[str, Any]]) -> str:
    """The failed calls counted by error type and HTTP status; "none" if none failed."""
    counts = Counter(
        (str(e.get("error_type")), e.get("status"))
        for e in events
        if e.get("event") == "decision_model_failed"
    )
    kinds = sorted(
        (kind if status is None else f"{kind} status {status}", count)
        for (kind, status), count in counts.items()
    )
    return ", ".join(f"{kind} x{count}" for kind, count in kinds) or "none"


def report(
    model: str, results: Sequence[Result], events: Sequence[dict[str, Any]]
) -> str:
    answered = [e for e in events if e.get("event") == "decision_answered"]
    latencies = [_number(e["latency_ms"]) for e in answered]
    cost = sum(_number(e.get("cost")) for e in answered)
    overall = score(results)
    p50, p95 = percentile(latencies, 0.5), percentile(latencies, 0.95)
    latency = f"latency p50 {_ms(p50)}  p95 {_ms(p95)}  ({len(answered)} answered, {len(results) - len(answered)} failed)"
    lines = [
        f"== {model}",
        f"accuracy {overall.correct}/{overall.total} = {overall.accuracy:.1%}",
        latency,
        f"total cost {cost:.6f}",
        f"failures: {_failures(events)}",
    ]
    by_site: dict[str, list[Result]] = defaultdict(list)
    for result in results:
        by_site[result.row.site].append(result)
    for site, site_results in sorted(by_site.items()):
        mine = score(site_results)
        lines.append(
            f"-- {site}: accuracy {mine.correct}/{mine.total} = {mine.accuracy:.1%}"
        )
        for result in site_results:
            if not result.right:
                got = "error" if result.error else repr(result.got)
                lines.append(
                    f"   wrong: {result.row.reply!r} expected {result.row.expected!r} got {got}"
                )
    return "\n".join(lines)


async def evaluate(
    settings: Settings, model: str, rows: Sequence[Row], http: httpx.AsyncClient | None
) -> str:
    classifier = GatewayIntentClassifier.from_settings(
        settings.model_copy(update={"decision_models": (model,)}), http=http
    )
    with capture_logs() as events:
        results = await run_rows(rows, classifier)
    return report(model, results, events)


def main(
    argv: Sequence[str] | None = None, *, http: httpx.AsyncClient | None = None
) -> int:
    rows = load_rows()
    sites = sorted({row.site for row in rows})
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--model", action="append", help="a model to score (repeatable)"
    )
    parser.add_argument("--site", choices=sites, help="only the rows of this site")
    args = parser.parse_args(argv)
    settings = Settings()
    # the report reads the adapter's info events, whatever the configured level
    configure_logging("info", sys.stderr)
    models = tuple(args.model or settings.decision_models)
    if args.site:
        rows = [row for row in rows if row.site == args.site]

    async def run() -> list[str]:
        return [await evaluate(settings, model, rows, http) for model in models]

    try:
        reports = asyncio.run(run())
    except GatewayNotConfigured as missing:
        _log.error("gateway_not_configured", detail=str(missing))
        return 2
    print("\n\n".join(reports))
    return 0


if __name__ == "__main__":
    sys.exit(main())
