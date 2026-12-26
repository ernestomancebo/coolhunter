"""Measure the closet's cutter and reader on a hand-labelled set of garment photos.

    just api closet-eval --photos ~/closet-eval/photos --labels ~/closet-eval/labels.json

This runs the real cutter and the real reader. Every photo that is cut costs one
hosted model call (AI_GATEWAY_API_KEY), so run it by hand. Photos, labels and
cutouts must stay outside the repository; give absolute paths.

The labels file is a JSON list, one entry for each photo:

    [
      {"photo": "01.jpg", "type": "shirt", "colour": "white", "usable": true},
      {"photo": "02.heic", "type": "t_shirt", "colour": "black", "is_print": true}
    ]

- photo     a file name inside --photos
- type      a garment type (domain/closet.py TYPES); the family follows from it
- colour    the main colour's name (domain/closet.py COLOURS)
- usable    your judgement of the cutout: the whole garment, little else and no
            visible hanger. Leave it out until you have seen the cutout.
- is_print  the photo has a printed face, so it is cut with the person check off

To judge the cutouts, make them first (no model call):

    just api closet-eval --photos DIR --labels FILE --cut-only --cutouts OUT

then set "usable" for each and run without --cut-only. A change to the cutter
makes those judgements stale.

A scored run needs at least 40 photos, each named once. The reading time is the
median over the photos that were cut and named; with none, that target is missed.

Exit code: 0 every target met, 1 a target missed, 2 it could not run. With
--cut-only no target is checked: 0 means only that cutouts were written (2 when
none was), and is not a pass.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from coolhunter_api.application.ports import (
    GarmentCutter,
    GarmentReader,
    NeedsRetake,
)
from coolhunter_api.domain.closet import (
    COLOURS,
    TYPES,
    Garment,
    Look,
    main_colour,
)
from pydantic import BaseModel, ConfigDict, TypeAdapter, field_validator

REPOSITORY = Path(__file__).resolve().parents[1]

# the plan's targets; they are not to be lowered to make a run pass
MIN_PHOTOS = 40  # the test set is about 60; a handful proves no share
MIN_USABLE = 0.90
MIN_FAMILY = 0.90
MIN_TYPE = 0.75
MIN_COLOUR = 0.85
MEDIAN_UNDER_SECONDS = 6.0

Adapters = Callable[[], tuple[GarmentCutter, GarmentReader]]
Clock = Callable[[], float]


class Label(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    photo: str
    type: str
    colour: str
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


@dataclass
class Result:
    label: Label
    seconds: float = 0.0
    cut: bool = False
    family: str | None = None
    type: str | None = None
    colour: str | None = None
    # why the photo was refused, or the model call failed
    note: str | None = None


async def evaluate(
    labels: Sequence[Label],
    photos: Path,
    cutter: GarmentCutter,
    reader: GarmentReader | None,
    *,
    clock: Clock,
    cutouts: Path | None = None,
) -> list[Result]:
    """One photo at a time, as a container does. No reader, no model call."""
    results = []
    for label in labels:
        result = Result(label)
        results.append(result)
        photo = (photos / label.photo).read_bytes()
        started = clock()
        try:
            cut = await cutter.cut(photo, allow_print=label.is_print)
        except NeedsRetake as refusal:
            result.note = f"refused ({refusal.reason})"
            result.seconds = clock() - started
            continue
        words = None
        if reader is not None:
            try:
                words = await reader.read(cut.on_grey)
            except Exception as error:  # noqa: BLE001 - counted as a wrong answer
                result.note = f"model call failed ({type(error).__name__})"
        result.seconds = clock() - started
        result.cut = True
        if cutouts is not None:
            cutouts.mkdir(parents=True, exist_ok=True)
            (cutouts / f"{label.photo}.jpg").write_bytes(cut.on_grey)
        # the colour the app would show
        colour = main_colour(
            Garment(
                id="eval", look=Look(colors=cut.colors), created_at=datetime.now(UTC)
            )
        )
        result.colour = colour.name if colour else None
        if words is not None:
            result.family, result.type = words.kind.family, words.kind.type
    return results


@dataclass
class Target:
    measure: str
    result: str
    target: str
    met: bool


def score(results: Sequence[Result]) -> list[Target]:
    total = len(results)

    def share(
        measure: str, minimum: float, right: Callable[[Result], bool], extra: str = ""
    ) -> Target:
        count = sum(map(right, results))
        return Target(
            measure,
            f"{count / total:.0%} ({count} of {total}){extra}",
            f"at least {minimum:.0%}",
            count / total >= minimum,
        )

    unjudged = sum(r.cut and r.label.usable is None for r in results)
    # a refusal or a failed call is quick and reads nothing
    times = [r.seconds for r in results if r.cut and r.note is None]
    median = statistics.median(times) if times else None
    return [
        share(
            "usable cutout",
            MIN_USABLE,
            lambda r: r.cut and r.label.usable is True,
            f", {unjudged} not judged" if unjudged else "",
        ),
        share("family", MIN_FAMILY, lambda r: r.family == TYPES[r.label.type].family),
        share("type", MIN_TYPE, lambda r: r.type == r.label.type),
        share("main colour", MIN_COLOUR, lambda r: r.colour == r.label.colour),
        Target(
            "median reading time",
            "no successful read" if median is None else f"{median:.1f} s",
            f"under {MEDIAN_UNDER_SECONDS:g} s",
            median is not None and median < MEDIAN_UNDER_SECONDS,
        ),
    ]


def _misses(result: Result) -> str | None:
    label, wrong = result.label, []
    if result.note:
        wrong.append(result.note)
    if result.cut:
        if label.usable is False:
            wrong.append("cutout not usable")
        if result.colour != label.colour:
            wrong.append(f"colour {result.colour}, labelled {label.colour}")
        if result.type != label.type:
            wrong.append(f"type {result.type} ({result.family}), labelled {label.type}")
    return f"{label.photo}: {'; '.join(wrong)}" if wrong else None


def report(results: Sequence[Result], targets: Sequence[Target]) -> str:
    rows = [line for line in map(_misses, results) if line]
    rows.append("")
    for t in targets:
        verdict = "met" if t.met else "MISSED"
        rows.append(f"{t.measure:<20} {t.result:<32} {t.target:<14} {verdict}")
    return "\n".join(rows)


def _real_adapters() -> tuple[GarmentCutter, GarmentReader]:
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
    from coolhunter_api.platform.settings import Settings

    settings = Settings()
    if settings.gateway_api_key is None:
        raise RuntimeError("set AI_GATEWAY_API_KEY: the reader calls a hosted model")
    adapters = ShopperAdaptersContainer(settings=settings)
    return adapters.garment_cutter(), adapters.garment_reader()


def main(
    argv: Sequence[str] | None = None,
    *,
    adapters: Adapters = _real_adapters,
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
    argv: Sequence[str] | None, adapters: Adapters, clock: Clock, minimum: int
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

    cutter, reader = adapters()
    results = asyncio.run(
        evaluate(
            labels,
            args.photos,
            cutter,
            None if args.cut_only else reader,
            clock=clock,
            cutouts=args.cutouts,
        )
    )
    if args.cut_only:
        refused = [f"{r.label.photo}: {r.note}" for r in results if not r.cut]
        print("\n".join(refused))
        written = len(results) - len(refused)
        print(f"{written} cutouts written; no target was checked: this is not a pass")
        return 0 if written else 2
    targets = score(results)
    print(report(results, targets))
    return 0 if all(t.met for t in targets) else 1


if __name__ == "__main__":
    sys.exit(main())
