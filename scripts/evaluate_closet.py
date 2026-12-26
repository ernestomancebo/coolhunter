"""Compare reader models on a hand-labelled set of garment photos.

    just api closet-eval --photos ~/closet-eval/photos --labels ~/closet-eval/labels.json

This runs the real cutter and the real reader. Each photo is cut once and the same
grey picture goes to every model of the grid, through the reader as the app builds
it: strict schema, zero data retention. By default the grid is openai/gpt-6-luna,
zai/glm-5.3-flash, deepseek/deepseek-v4.1-flash and alibaba/qwen3.8-flash; give
--model once for each model to replace that list. Every photo that is cut costs one
hosted call per model (AI_GATEWAY_API_KEY), so run it by hand. Photos, labels and
cutouts must stay outside the repository; give absolute paths.

The labels file is a JSON list, one entry for each photo:

    [
      {"photo": "01.jpg", "type": "shirt", "colour": "white", "usable": true},
      {"photo": "02.heic", "type": "t_shirt", "colour": "black", "is_print": true}
    ]

- photo     a file name inside --photos
- type      a garment type (domain/closet.py TYPES); the family follows from it
- colour    the main colour's name (domain/closet.py COLOURS)
- pattern   optional (domain/closet.py Pattern); scored only where given, no target
- usable    your judgement of the cutout: the whole garment, little else and no
            visible hanger. Leave it out until you have seen the cutout.
- is_print  the photo has a printed face, so it is cut with the person check off

To judge the cutouts, make them first (no model call):

    just api closet-eval --photos DIR --labels FILE --cut-only --cutouts OUT

then set "usable" for each and run without --cut-only. A change to the cutter
makes those judgements stale.

A scored run needs at least 40 photos, each named once. The usable cutout and the
main colour come from the cutter, so they are the same for every model. A failed
read (an error, or an answer that names neither family nor type) counts as a wrong
answer and shows its error class. The median times are over the successful reads:
"read s" is the model call, "total s" adds that photo's cut and is what the 6
second target judges; with no successful read that target is missed.

"per 100" averages the calls the Gateway priced and says how many, as (priced/made):
a reply cut at the token cap or a call that timed out reports no cost, though it may
still be billed.

Exit code, judged on the reader model in the settings (closet_reader_model, the one
that would ship): 0 every target met, 1 a target missed, 2 it could not run (also when
every one of its reads failed on the credential or the connection), or that model is
not in the grid. The other models' rows never change it. With
--cut-only no target is checked: 0 means only that cutouts were written (2 when
none was), and is not a pass.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, get_args

import openai
from coolhunter_api.application.ports import (
    GarmentCutter,
    GarmentReader,
    GarmentWords,
    NeedsRetake,
)
from coolhunter_api.domain.closet import (
    COLOURS,
    TYPES,
    Garment,
    Look,
    Pattern,
    main_colour,
)
from coolhunter_api.infrastructure import turn_cost
from coolhunter_api.infrastructure.gateway_llm import GatewayNotConfigured
from coolhunter_api.platform.errors import UpstreamError
from pydantic import BaseModel, ConfigDict, TypeAdapter, field_validator

if TYPE_CHECKING:
    from coolhunter_api.platform.settings import Settings

REPOSITORY = Path(__file__).resolve().parents[1]

# the plan's targets; they are not to be lowered to make a run pass
MIN_PHOTOS = 40  # the test set is about 60; a handful proves no share
MIN_USABLE = 0.90
MIN_FAMILY = 0.90
MIN_TYPE = 0.75
MIN_COLOUR = 0.85
MEDIAN_UNDER_SECONDS = 6.0

MODELS = (
    "openai/gpt-6-luna",
    "zai/glm-5.3-flash",
    "deepseek/deepseek-v4.1-flash",
    "alibaba/qwen3.8-flash",
)

# a read that failed so never got as far as the model (a timeout did: it is slowness)
_UNREACHED = (
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.APIConnectionError,
    GatewayNotConfigured,
)

ReaderFor = Callable[[str], GarmentReader]
Clock = Callable[[], float]


class Label(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    photo: str
    type: str
    colour: str
    pattern: str | None = None
    usable: bool | None = None
    is_print: bool = False

    @field_validator("photo")
    @classmethod
    def _a_file_name(cls, value: str) -> str:
        if value != Path(value).name:
            raise ValueError("must be a file name, without folders")
        return value

    @field_validator("type")
    @classmethod
    def _a_type(cls, value: str) -> str:
        if value not in TYPES:
            raise ValueError(f"unknown type {value!r}")
        return value

    @field_validator("colour")
    @classmethod
    def _a_colour(cls, value: str) -> str:
        if value not in COLOURS:
            raise ValueError(f"unknown colour {value!r}")
        return value

    @field_validator("pattern")
    @classmethod
    def _a_pattern(cls, value: str | None) -> str | None:
        if value is not None and value not in get_args(Pattern):
            raise ValueError(f"unknown pattern {value!r}")
        return value


@dataclass(frozen=True)
class Adapters:
    cutter: GarmentCutter
    reader_for: ReaderFor
    # the reader model in the settings: the one that would ship
    shipping: str


@dataclass
class Photo:
    """What the cutter made of one photo, the same for every model."""

    label: Label
    seconds: float = 0.0
    on_grey: bytes | None = None  # None: refused
    colour: str | None = None
    refusal: str | None = None


@dataclass
class Read:
    """One model on one grey picture."""

    seconds: float
    words: GarmentWords | None = None
    failure: str | None = None  # an error class, never its text
    cost: float | None = None  # what the Gateway said it cost, if it said
    unreached: bool = False  # it failed on the credential or the connection


async def cut_photo(
    label: Label, photos: Path, cutter: GarmentCutter, clock: Clock
) -> Photo:
    photo = (photos / label.photo).read_bytes()
    started = clock()
    try:
        cut = await cutter.cut(photo, allow_print=label.is_print)
    except NeedsRetake as refusal:
        return Photo(label, clock() - started, refusal=refusal.reason)
    seconds = clock() - started
    # the colour the app would show
    colour = main_colour(
        Garment(id="eval", look=Look(colors=cut.colors), created_at=datetime.now(UTC))
    )
    return Photo(label, seconds, cut.on_grey, colour.name if colour else None)


async def read_picture(reader: GarmentReader, on_grey: bytes, clock: Clock) -> Read:
    words, failure, cause = None, None, None
    started = clock()
    with turn_cost.listing() as costs:
        try:
            words = await reader.read(on_grey)
        except UpstreamError as error:
            # the reader empties its errors; the class of the cause is safe to show
            cause = error.__context__
            failure = type(cause).__name__ if cause else "UnusableAnswer"
        except Exception as error:  # noqa: BLE001 - counted as a wrong answer
            cause = error
            failure = type(error).__name__
    seconds = clock() - started
    if words is not None and words.kind.family is None and words.kind.type is None:
        words, failure = None, "UnusableAnswer"
    unreached = isinstance(cause, _UNREACHED) and not isinstance(
        cause, openai.APITimeoutError
    )
    cost = sum(costs) if costs else None
    return Read(seconds, words, failure, cost, unreached)


async def evaluate(
    labels: Sequence[Label],
    photos: Path,
    cutter: GarmentCutter,
    readers: dict[str, GarmentReader],
    *,
    clock: Clock,
    cutouts: Path | None = None,
) -> tuple[list[Photo], dict[str, list[Read | None]]]:
    """One call at a time, so each is timed alone. No readers, no model call."""
    cuts: list[Photo] = []
    reads: dict[str, list[Read | None]] = {model: [] for model in readers}
    for label in labels:
        photo = await cut_photo(label, photos, cutter, clock)
        cuts.append(photo)
        if cutouts is not None and photo.on_grey is not None:
            cutouts.mkdir(parents=True, exist_ok=True)
            (cutouts / f"{label.photo}.jpg").write_bytes(photo.on_grey)
        for model, reader in readers.items():
            reads[model].append(
                None
                if photo.on_grey is None
                else await read_picture(reader, photo.on_grey, clock)
            )
    return cuts, reads


@dataclass
class Share:
    count: int
    total: int

    @property
    def value(self) -> float:
        return self.count / self.total

    def __str__(self) -> str:
        return f"{self.value:.0%}"


def usable_share(photos: Sequence[Photo]) -> Share:
    good = sum(p.on_grey is not None and p.label.usable is True for p in photos)
    return Share(good, len(photos))


@dataclass
class Row:
    """One model's line of the grid."""

    model: str
    family: Share
    type: Share
    colour: Share
    pattern: Share | None
    failed: int
    cut: int
    read_seconds: float | None
    total_seconds: float | None
    cost_per_100: float | None
    priced: int  # the reads whose cost the Gateway reported
    unreached: bool  # there were reads, and none got as far as the model
    missed: list[str]  # the targets it missed, the cutout's included


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def score(model: str, photos: Sequence[Photo], reads: Sequence[Read | None]) -> Row:
    pairs = list(zip(photos, reads, strict=True))

    def share(right: Callable[[Photo, GarmentWords | None], bool]) -> Share:
        return Share(
            sum(right(p, r.words if r else None) for p, r in pairs), len(pairs)
        )

    family = share(
        lambda p, w: w is not None and w.kind.family == TYPES[p.label.type].family
    )
    type_ = share(lambda p, w: w is not None and w.kind.type == p.label.type)
    colour = share(lambda p, _: p.colour == p.label.colour)
    patterned = [(p, r) for p, r in pairs if p.label.pattern is not None]
    pattern = None
    if patterned:
        right = sum(
            r is not None and r.words is not None and r.words.pattern == p.label.pattern
            for p, r in patterned
        )
        pattern = Share(right, len(patterned))
    # a refusal or a failed call is quick and reads nothing
    good = [(p, r) for p, r in pairs if r is not None and r.failure is None]
    total_seconds = _median([p.seconds + r.seconds for p, r in good])
    costs = [r.cost for r in reads if r is not None and r.cost is not None]
    met = {
        "usable cutout": usable_share(photos).value >= MIN_USABLE,
        "family": family.value >= MIN_FAMILY,
        "type": type_.value >= MIN_TYPE,
        "colour": colour.value >= MIN_COLOUR,
        "median": total_seconds is not None and total_seconds < MEDIAN_UNDER_SECONDS,
    }
    return Row(
        model=model,
        family=family,
        type=type_,
        colour=colour,
        pattern=pattern,
        failed=sum(r is not None and r.failure is not None for r in reads),
        cut=sum(r is not None for r in reads),
        read_seconds=_median([r.seconds for _, r in good]),
        total_seconds=total_seconds,
        cost_per_100=100 * statistics.mean(costs) if costs else None,
        priced=len(costs),
        unreached=any(r is not None for r in reads)
        and all(r.unreached for r in reads if r is not None),
        missed=[measure for measure, ok in met.items() if not ok],
    )


def _cutter_misses(photo: Photo) -> str | None:
    label, wrong = photo.label, []
    if photo.refusal:
        wrong.append(f"refused ({photo.refusal})")
    else:
        if label.usable is False:
            wrong.append("cutout not usable")
        if photo.colour != label.colour:
            wrong.append(f"colour {photo.colour}, labelled {label.colour}")
    return f"{label.photo}: {'; '.join(wrong)}" if wrong else None


def _reader_misses(photo: Photo, read: Read | None) -> str | None:
    if read is None:
        return None
    label, wrong = photo.label, []
    if read.words is None:
        wrong.append(f"failed read ({read.failure})")
    else:
        kind = read.words.kind
        if kind.type != label.type:
            wrong.append(f"type {kind.type} ({kind.family}), labelled {label.type}")
        if label.pattern is not None and read.words.pattern != label.pattern:
            wrong.append(f"pattern {read.words.pattern}, labelled {label.pattern}")
    return f"  {label.photo}: {'; '.join(wrong)}" if wrong else None


def _table(rows: Sequence[Row]) -> list[str]:
    def seconds(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1f}"

    table = [
        (
            "model",
            "family",
            "type",
            "colour",
            "pattern",
            "failed",
            "read s",
            "total s",
            "per 100",
            "verdict",
        )
    ]
    for row in rows:
        cost = row.cost_per_100
        table.append(
            (
                row.model,
                str(row.family),
                str(row.type),
                str(row.colour),
                "n/a" if row.pattern is None else str(row.pattern),
                f"{row.failed} of {row.cut}",
                seconds(row.read_seconds),
                seconds(row.total_seconds),
                "n/a" if cost is None else f"{cost:.4f} ({row.priced}/{row.cut})",
                f"FAIL ({', '.join(row.missed)})" if row.missed else "pass",
            )
        )
    widths = [max(map(len, column)) for column in zip(*table, strict=True)]
    return [
        "  ".join(
            cell.ljust(width) for cell, width in zip(line, widths, strict=True)
        ).rstrip()
        for line in table
    ]


def report(
    photos: Sequence[Photo],
    reads: dict[str, list[Read | None]],
    rows: Sequence[Row],
) -> str:
    lines = [line for line in map(_cutter_misses, photos) if line]
    for model, own in reads.items():
        if misses := [line for line in map(_reader_misses, photos, own) if line]:
            lines += [f"{model}:", *misses]
    usable = usable_share(photos)
    unjudged = sum(p.on_grey is not None and p.label.usable is None for p in photos)
    lines += [
        "",
        f"usable cutout (every model): {usable} ({usable.count} of {usable.total})"
        + (f", {unjudged} not judged" if unjudged else "")
        + f", at least {MIN_USABLE:.0%}: "
        + ("met" if usable.value >= MIN_USABLE else "MISSED"),
        "",
        *_table(rows),
        "",
        (
            f"targets: family at least {MIN_FAMILY:.0%}, type at least "
            f"{MIN_TYPE:.0%}, colour at least {MIN_COLOUR:.0%}, median total s "
            f"under {MEDIAN_UNDER_SECONDS:g} s; pattern has none"
        ),
        (
            "per 100: US dollars for 100 photos, from the calls the Gateway priced "
            "(priced/made); an unpriced call may still be billed"
        ),
    ]
    for model, own in reads.items():
        if failures := Counter(r.failure for r in own if r and r.failure):
            listed = ", ".join(f"{name} ({n})" for name, n in failures.items())
            lines.append(f"{model}: failed reads: {listed}")
    return "\n".join(lines)


def _reader_for(settings: Settings) -> ReaderFor:
    """The app's own reader, wired for another model and nothing else changed."""
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer

    def reader_for(model: str) -> GarmentReader:
        chosen = settings.model_copy(update={"closet_reader_model": model})
        return ShopperAdaptersContainer(settings=chosen).garment_reader()

    return reader_for


def _real_adapters() -> Adapters:
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
    from coolhunter_api.platform.settings import Settings

    settings = Settings()
    if settings.gateway_api_key is None:
        raise RuntimeError("set AI_GATEWAY_API_KEY: the reader calls a hosted model")
    return Adapters(
        ShopperAdaptersContainer(settings=settings).garment_cutter(),
        _reader_for(settings),
        settings.closet_reader_model,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    adapters: Callable[[], Adapters] = _real_adapters,
    clock: Clock = time.perf_counter,
    minimum: int = MIN_PHOTOS,
) -> int:
    try:
        return _main(argv, adapters, clock, minimum)
    except Exception as error:  # noqa: BLE001 - a crash is not a missed target
        # only a missing file's message is shown: others may quote settings
        detail = f": {error}" if isinstance(error, OSError | RuntimeError) else ""
        print(f"cannot run: {type(error).__name__}{detail}", file=sys.stderr)
        return 2


def _main(
    argv: Sequence[str] | None,
    adapters: Callable[[], Adapters],
    clock: Clock,
    minimum: int,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--photos", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--cutouts", type=Path, help="write each cutout on grey here")
    parser.add_argument(
        "--cut-only", action="store_true", help="make the cutouts; call no model"
    )
    parser.add_argument(
        "--model",
        action="append",
        dest="models",
        metavar="MODEL",
        help="a reader model for the grid, once each; replaces the default list",
    )
    args = parser.parse_args(argv)
    for path in (args.photos, args.labels, args.cutouts):
        if path is not None and path.resolve().is_relative_to(REPOSITORY):
            parser.error("photos, labels and cutouts must be outside the repository")
    if args.cut_only and args.cutouts is None:
        parser.error("--cut-only needs --cutouts")
    try:
        labels = TypeAdapter(list[Label]).validate_json(args.labels.read_bytes())
    except (OSError, ValueError) as error:
        parser.error(f"cannot read the labels: {error}")
    if not labels:
        parser.error("the labels file is empty")
    names = [x.photo for x in labels]
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        parser.error(f"named more than once: {', '.join(repeated)}")
    if not args.cut_only and len(labels) < minimum:
        parser.error(f"a scored run needs at least {minimum} photos, not {len(labels)}")
    if missing := [x.photo for x in labels if not (args.photos / x.photo).is_file()]:
        parser.error(f"no such photo: {', '.join(missing)}")

    built = adapters()
    models = [] if args.cut_only else list(dict.fromkeys(args.models or MODELS))
    photos, reads = asyncio.run(
        evaluate(
            labels,
            args.photos,
            built.cutter,
            {model: built.reader_for(model) for model in models},
            clock=clock,
            cutouts=args.cutouts,
        )
    )
    if args.cut_only:
        refused = [
            f"{p.label.photo}: refused ({p.refusal})" for p in photos if p.refusal
        ]
        print("\n".join(refused))
        written = len(photos) - len(refused)
        print(f"{written} cutouts written; no target was checked: this is not a pass")
        return 0 if written else 2
    rows = [score(model, photos, own) for model, own in reads.items()]
    print(report(photos, reads, rows))
    shipping = next((row for row in rows if row.model == built.shipping), None)
    if shipping is None:
        print(
            f"no verdict: {built.shipping}, the reader model in the settings, "
            "is not in the grid",
            file=sys.stderr,
        )
        return 2
    if shipping.unreached:
        print(
            f"cannot run: no read by {built.shipping} got as far as the model; "
            "check the credential and the connection",
            file=sys.stderr,
        )
        return 2
    return 1 if shipping.missed else 0


if __name__ == "__main__":
    sys.exit(main())
