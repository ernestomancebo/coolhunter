"""Write the phrasings of the shopper's fixed lines: `python -m coolhunter_api.entrypoints.phrasings`.

Asks the shopper model on AI Gateway (AI_GATEWAY_API_KEY) for other wordings of
every fixed line in PHRASES that has none yet, keeps those that hold the line's
required words, and rewrites application/phrasings.json. Lines whose canonical
wording no longer exists are dropped. `--all` writes every line again.

Run it by hand, read the diff, and commit the file: the shopper only ever says
reviewed wordings (see application/phrasebook).
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

from coolhunter_api.application import colour_study, facts, forget_me
from coolhunter_api.application.phrasebook import PHRASINGS_FILE, Phrase
from coolhunter_api.entrypoints import shopper_api, shopper_graph
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

# every fixed line the shopper says through its Phrasebook
ALL_PHRASES: tuple[Phrase, ...] = (
    *colour_study.PHRASES,
    *facts.PHRASES,
    *forget_me.PHRASES,
    *shopper_graph.PHRASES,
    *shopper_api.PHRASES,
)
OUTPUT = Path(colour_study.__file__).resolve().parent / PHRASINGS_FILE
COUNT = 5
# a phrasing may run a little longer than its line, never much
MAX_GROWTH = 1.5

Writer = Callable[[Phrase, int], Awaitable[Sequence[str]]]
_log = structlog.get_logger()

PROMPT = """You write alternative wordings for one fixed line a personal shopper chat assistant says, so it does not sound robotic when the line comes up again.

Write {count} different wordings of the line. Each one:
- says the same thing, with the same facts, promises and options, and adds nothing;
- keeps every one of these words or phrases exactly as written: {must_say};
- sounds warm, plain and natural, like a friendly stylist texting; no emoji, no exclamation marks in a row;
- is about as long as the line, never much longer.

The line:
{line}"""


class _Wordings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wordings: list[str]


def usable(phrase: Phrase, wordings: Iterable[str], count: int) -> list[str]:
    """The distinct wordings that keep the required words and the length, up to `count`."""
    limit = int(len(phrase.text) * MAX_GROWTH) + 20
    kept: list[str] = []
    for wording in (" ".join(w.split()) for w in wordings):
        if (
            wording
            and wording != phrase.text
            and wording not in kept
            and not phrase.missing(wording)
            and len(wording) <= limit
        ):
            kept.append(wording)
    return kept[:count]


async def refresh(
    current: Mapping[str, Sequence[str]],
    phrases: Sequence[Phrase],
    write: Writer,
    *,
    count: int = COUNT,
    everything: bool = False,
) -> dict[str, list[str]]:
    """The phrasings for `phrases`: kept from `current`, written where missing."""
    out: dict[str, list[str]] = {}
    for phrase in phrases:
        kept = [] if everything else usable(phrase, current.get(phrase.text, ()), count)
        if not kept:
            kept = usable(phrase, await write(phrase, count), count)
            _log.info("phrasings_written", kept=len(kept), asked=count)
        if kept:
            out[phrase.text] = kept
    return dict(sorted(out.items()))


def gateway_writer(settings: Settings) -> Writer:
    """Writes wordings with the shopper model; warmer than the chat's temperature 0."""
    from coolhunter_api.infrastructure.gateway_llm import GatewayChats

    chats = GatewayChats.from_settings(settings)

    async def write(phrase: Phrase, count: int) -> Sequence[str]:
        model = chats().model_copy(update={"temperature": 0.9})
        structured = model.with_structured_output(
            _Wordings, method="json_schema", strict=True
        )
        prompt = PROMPT.format(
            count=count,
            must_say=", ".join(f'"{w}"' for w in phrase.must_say) or "(none)",
            line=phrase.text,
        )
        answer = await structured.ainvoke(prompt)
        assert isinstance(answer, _Wordings)
        return answer.wordings

    return write


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="write every line again")
    parser.add_argument("--count", type=int, default=COUNT)
    args = parser.parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level, sys.stderr)
    current = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    phrasings = asyncio.run(
        refresh(
            current,
            ALL_PHRASES,
            gateway_writer(settings),
            count=args.count,
            everything=args.all,
        )
    )
    OUTPUT.write_text(
        json.dumps(phrasings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _log.info("phrasings_saved", lines=len(phrasings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
