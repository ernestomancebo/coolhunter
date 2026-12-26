"""scripts/evaluate_closet.py: the scoring, with fakes. No model is ever called."""

import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest
from coolhunter_api.application.ports import CutGarment, GarmentWords, NeedsRetake
from coolhunter_api.domain.closet import COLOURS, GarmentColour, Kind, lab_of
from coolhunter_api.testing import FakeGarmentCutter, FakeGarmentReader

ROOT = Path(__file__).resolve().parents[3]


def _load():
    spec = importlib.util.spec_from_file_location(
        "evaluate_closet", ROOT / "scripts" / "evaluate_closet.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()


def cut(name: str, colour: str = "navy") -> CutGarment:
    return CutGarment(
        picture=b"webp",
        on_grey=name.encode(),
        colors=(GarmentColour(name=colour, lab=lab_of(COLOURS[colour]), share=1.0),),
    )


def words(type_: str | None, family: str) -> GarmentWords:
    return GarmentWords(
        kind=Kind(family=family, type=type_), pattern=None, details=(), material=None
    )


def closet(tmp_path: Path, labels: list[dict]) -> tuple[Path, Path]:
    photos = tmp_path / "photos"
    photos.mkdir()
    for label in labels:
        (photos / label["photo"]).write_bytes(label["photo"].encode())
    file = tmp_path / "labels.json"
    file.write_text(json.dumps(labels))
    return photos, file


def label(n: int, **changed) -> dict:
    return {
        "photo": f"{n:02}.jpg",
        "type": "t_shirt",
        "colour": "navy",
        "usable": True,
        **changed,
    }


def run(tmp_path, labels, *, cuts=None, said=None, seconds=1.0, extra=(), minimum=1):
    photos, file = closet(tmp_path, labels)
    scripted = {item["photo"].encode(): cut(item["photo"]) for item in labels} | {
        name.encode(): value for name, value in (cuts or {}).items()
    }
    cutter = FakeGarmentCutter(scripted)
    reader = FakeGarmentReader(
        {name.encode(): value for name, value in (said or {}).items()}
    )
    # each photo reads the clock twice
    ticks = itertools.count(step=seconds)
    code = ev.main(
        ["--photos", str(photos), "--labels", str(file), *extra],
        adapters=lambda: (cutter, reader),
        clock=lambda: next(ticks),
        minimum=minimum,
    )
    return code, cutter, reader


def line(output: str, measure: str) -> str:
    return next(row for row in output.splitlines() if row.startswith(measure))


def test_every_target_met_exits_0(tmp_path, capsys):
    code, _, reader = run(tmp_path, [label(1), label(2)])

    out = capsys.readouterr().out
    assert code == 0
    assert len(reader.calls) == 2
    for measure in ("usable cutout", "family", "type", "main colour", "median"):
        assert line(out, measure).endswith("met")
    assert "100%" in line(out, "usable cutout")
    assert "90%" in line(out, "usable cutout")
    assert "under 6 s" in line(out, "median")


@pytest.mark.parametrize(
    ("measure", "right", "met"),
    [
        ("usable cutout", 9, True),
        ("usable cutout", 8, False),
        ("family", 9, True),
        ("family", 8, False),
        ("type", 8, True),
        ("type", 7, False),
        ("main colour", 9, True),
        ("main colour", 8, False),
    ],
)
def test_each_target_has_its_own_bar(tmp_path, capsys, measure, right, met):
    wrong = [n for n in range(10) if n >= right]
    labels = [
        label(n, usable=not (measure == "usable cutout" and n in wrong))
        for n in range(10)
    ]
    cuts, said = {}, {}
    for n in wrong:
        name = f"{n:02}.jpg"
        if measure == "family":
            said[name] = words(None, "shirt")
        if measure == "type":
            said[name] = words("polo", "top")
        if measure == "main colour":
            cuts[name] = cut(name, "red")

    code, _, _ = run(tmp_path, labels, cuts=cuts, said=said)

    out = capsys.readouterr().out
    assert line(out, measure).endswith(" met" if met else "MISSED")
    if measure in ("usable cutout", "main colour"):
        assert code == (0 if met else 1)
    if measure == "family":
        # a wrong family is a wrong type too: 8 and 9 of 10 both pass 75%
        assert line(out, "type").endswith(" met")


def test_main_colour_needs_85_percent(tmp_path, capsys):
    labels = [label(n) for n in range(20)]
    cuts = {f"{n:02}.jpg": cut(f"{n:02}.jpg", "red") for n in range(3)}

    code, _, _ = run(tmp_path, labels, cuts=cuts)

    assert code == 0
    assert "85%" in line(capsys.readouterr().out, "main colour")


@pytest.mark.parametrize(("seconds", "code"), [(5.9, 0), (6.0, 1)])
def test_the_median_must_be_under_6_seconds(tmp_path, capsys, seconds, code):
    got, _, _ = run(tmp_path, [label(1)], seconds=seconds)

    assert got == code


def test_a_refused_photo_counts_against_every_target(tmp_path, capsys):
    cuts = {"01.jpg": NeedsRetake("too_alike")}

    code, _, reader = run(tmp_path, [label(1)], cuts=cuts)

    out = capsys.readouterr().out
    assert code == 1
    assert reader.calls == []
    for measure in ("usable cutout", "family", "type", "main colour"):
        assert "0%" in line(out, measure)
    assert "01.jpg: refused (too_alike)" in out


def test_a_cutout_nobody_judged_is_not_counted_as_usable(tmp_path, capsys):
    unjudged = label(1)
    del unjudged["usable"]

    code, _, _ = run(tmp_path, [unjudged, label(2)])

    out = capsys.readouterr().out
    assert code == 1
    assert "1 not judged" in line(out, "usable cutout")
    assert line(out, "usable cutout").endswith("MISSED")


def test_a_failed_model_call_keeps_the_colour_and_loses_the_type(tmp_path, capsys):
    said = {"01.jpg": RuntimeError("secret detail")}

    code, _, _ = run(tmp_path, [label(1)], said=said)

    out = capsys.readouterr().out
    assert code == 1
    assert "100%" in line(out, "main colour")
    assert "0%" in line(out, "type")
    assert "model call failed (RuntimeError)" in out
    assert "secret detail" not in out


def test_a_print_is_cut_with_the_person_check_off(tmp_path):
    _, cutter, _ = run(tmp_path, [label(1, is_print=True), label(2)])

    assert [allow for _, allow in cutter.calls] == [True, False]


def test_cut_only_writes_the_cutouts_and_calls_no_model(tmp_path):
    out = tmp_path / "cutouts"

    code, _, reader = run(
        tmp_path, [label(1)], extra=("--cut-only", "--cutouts", str(out))
    )

    assert code == 0
    assert reader.calls == []
    assert (out / "01.jpg.jpg").read_bytes() == b"01.jpg"


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "kilt"},
        {"colour": "mauve"},
        {"color": "navy"},
        {"photo": "../01.jpg"},
    ],
)
def test_bad_labels_stop_before_anything_is_read(tmp_path, bad):
    photos, file = closet(tmp_path, [label(1)])
    file.write_text(json.dumps([label(1, **bad)]))

    def adapters():
        raise AssertionError("nothing is built for bad labels")

    with pytest.raises(SystemExit) as stop:
        ev.main(
            ["--photos", str(photos), "--labels", str(file)],
            adapters=adapters,
            minimum=1,
        )

    assert stop.value.code == 2


@pytest.mark.parametrize("flag", ["--photos", "--labels", "--cutouts"])
def test_nothing_of_the_test_set_may_live_in_the_repository(tmp_path, flag):
    photos, file = closet(tmp_path, [label(1)])
    paths = {"--photos": photos, "--labels": file, "--cutouts": tmp_path / "c"}
    paths[flag] = ROOT / "scripts" / "nothing"

    with pytest.raises(SystemExit) as stop:
        ev.main(
            [str(part) for pair in paths.items() for part in pair],
            adapters=lambda: (FakeGarmentCutter(), FakeGarmentReader()),
            minimum=1,
        )

    assert stop.value.code == 2


def test_a_missing_photo_stops_before_anything_is_read(tmp_path):
    photos, file = closet(tmp_path, [label(1)])
    (photos / "01.jpg").unlink()

    with pytest.raises(SystemExit) as stop:
        ev.main(
            ["--photos", str(photos), "--labels", str(file)],
            adapters=lambda: (FakeGarmentCutter(), FakeGarmentReader()),
        )

    assert stop.value.code == 2


@pytest.mark.parametrize(("count", "code"), [(39, 2), (40, 0)])
def test_a_scored_run_needs_40_photos(tmp_path, count, code):
    labels = [label(n) for n in range(count)]
    photos, file = closet(tmp_path, labels)
    argv = ["--photos", str(photos), "--labels", str(file)]
    scripted = {item["photo"].encode(): cut(item["photo"]) for item in labels}

    def go():
        return ev.main(
            argv,
            adapters=lambda: (FakeGarmentCutter(scripted), FakeGarmentReader()),
            clock=itertools.count().__next__,
        )

    if code == 2:
        with pytest.raises(SystemExit) as stop:
            go()
        assert stop.value.code == 2
    else:
        assert go() == 0


def test_a_photo_named_twice_is_refused(tmp_path):
    photos, file = closet(tmp_path, [label(1)])
    file.write_text(json.dumps([label(1), label(1)]))

    with pytest.raises(SystemExit) as stop:
        ev.main(
            ["--photos", str(photos), "--labels", str(file)],
            adapters=lambda: (FakeGarmentCutter(), FakeGarmentReader()),
            minimum=1,
        )

    assert stop.value.code == 2


def test_the_median_counts_successful_reads_only(tmp_path, capsys):
    # one slow read, and two quick answers that read nothing
    photos, file = closet(tmp_path, [label(n) for n in range(3)])
    cutter = FakeGarmentCutter(
        {
            b"00.jpg": cut("00.jpg"),
            b"01.jpg": NeedsRetake("person"),
            b"02.jpg": cut("02.jpg"),
        }
    )
    reader = FakeGarmentReader({b"02.jpg": RuntimeError()})
    ticks = iter([0, 7, 10, 11, 20, 21])

    ev.main(
        ["--photos", str(photos), "--labels", str(file)],
        adapters=lambda: (cutter, reader),
        clock=lambda: next(ticks),
        minimum=1,
    )

    row = line(capsys.readouterr().out, "median")
    assert "7.0 s" in row
    assert row.endswith("MISSED")


def test_no_successful_read_misses_the_time_target(tmp_path, capsys):
    code, _, _ = run(tmp_path, [label(1)], said={"01.jpg": RuntimeError()})

    row = line(capsys.readouterr().out, "median")
    assert code == 1
    assert "no successful read" in row
    assert row.endswith("MISSED")


def test_cut_only_says_it_passed_nothing(tmp_path, capsys):
    extra = ("--cut-only", "--cutouts", str(tmp_path / "out"))

    code, _, _ = run(tmp_path, [label(1)], extra=extra)

    assert code == 0
    assert "not a pass" in capsys.readouterr().out


def test_cut_only_with_no_cutout_at_all_could_not_run(tmp_path):
    extra = ("--cut-only", "--cutouts", str(tmp_path / "out"))
    cuts = {"01.jpg": NeedsRetake("person")}

    code, _, _ = run(tmp_path, [label(1)], cuts=cuts, extra=extra)

    assert code == 2


@pytest.mark.parametrize("error", [FileNotFoundError("no weights"), RuntimeError()])
def test_an_unexpected_error_is_exit_2_not_a_miss(tmp_path, capsys, error):
    code, _, _ = run(tmp_path, [label(1)], cuts={"01.jpg": error})

    assert code == 2
    assert type(error).__name__ in capsys.readouterr().err
