"""A few eval rows against the real model through AI Gateway.

Paid, so they are marked `llm` and left out of every run unless asked for:

    doppler run -p coolhunter-vision -c prod_staging --silent -- \\
        env VERCEL_ENV=local-eval uv run pytest -m llm packages/api/tests/test_agent_live.py

The stubbed-tool rows are the same ones `entrypoints.evals --suite agent` scores.
"""

import asyncio
import os

import pytest
from coolhunter_api.entrypoints import agent_eval
from coolhunter_api.platform.settings import Settings

MODEL = os.environ.get("COOLHUNTER_LIVE_MODEL", "deepseek/deepseek-v4.1-flash")
ROWS = ("open_new_user", "size_needs_class", "forget_asks_first")

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        not (
            os.environ.get("AI_GATEWAY_API_KEY")
            or os.environ.get("COOLHUNTER_AI_GATEWAY_API_KEY")
        ),
        reason="set AI_GATEWAY_API_KEY to run against AI Gateway",
    ),
]


@pytest.fixture
def chat():  # one per test: a client cannot outlive the event loop it ran in
    return agent_eval.gateway_chat(Settings(), MODEL)


@pytest.fixture(scope="module")
def prompt():
    return agent_eval.load_prompt()


@pytest.mark.parametrize("row", ROWS)
def test_the_model_passes_the_row(chat, prompt, row):
    case = next(c for c in agent_eval.load_cases() if c.name == row)
    outcome = asyncio.run(agent_eval.answer(chat, case, prompt=prompt))
    assert outcome.failure is None
    failed = [
        name
        for name, ok in agent_eval.score(
            case, outcome, agent_eval.AgentPolicy()
        ).items()
        if not ok
    ]
    assert not failed, f"{row}: {failed}"
