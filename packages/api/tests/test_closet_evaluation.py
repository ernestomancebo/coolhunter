"""scripts/evaluate_closet.py: the grid and its scoring, with fakes. No model is ever called."""

import importlib.util
import json
import re
import sys
from pathlib import Path

import httpx
import pytest
from coolhunter_api.application.ports import CutGarment, GarmentWords, NeedsRetake
from coolhunter_api.domain.closet import COLOURS, GarmentColour, Kind, lab_of
from coolhunter_api.infrastructure.garment_reader import SCHEMA, GatewayGarmentReader
from coolhunter_api.infrastructure.gateway_llm import GatewayChats
from coolhunter_api.platform.settings import Settings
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


def words(type_: str | None, family: str | None, pattern=None) -> GarmentWords:
    return GarmentWords(
        kind=Kind(family=family, type=type_), pattern=pattern, details=(), material=None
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


GPT, GLM, DEEPSEEK, QWEN = MODELS = (
    "openai/gpt-6-luna",
    "zai/glm-5.3-flash",
    "deepseek/deepseek-v4.1-flash",
    "alibaba/qwen3.8-flash",
)


class Clock:
    """Moves only when a fake spends time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Cutter(FakeGarmentCutter):
    def __init__(self, scripted, clock: Clock, seconds: float) -> None:
        super().__init__(scripted)
        self._clock, self._seconds = clock, seconds

    async def cut(self, photo, *, allow_print=False):
        self._clock.now += self._seconds
        return await super().cut(photo, allow_print=allow_print)


class Reader(FakeGarmentReader):
    """`seconds` for each call: one number, or one by picture."""

    def __init__(self, scripted, clock: Clock, seconds) -> None:
        super().__init__(scripted)
        self._clock, self._seconds = clock, seconds

    async def read(self, on_grey):
        each = self._seconds
        self._clock.now += each[on_grey] if isinstance(each, dict) else each
        return await super().read(on_grey)


def run(
    tmp_path,
    labels,
    *,
    cuts=None,
    said=None,
    seconds=1.0,
    extra=(),
    minimum=1,
    models=(GPT,),
    shipping=GPT,
    by_model=None,
):
    """`said` is every model's answers; `by_model` gives one model its own
    "said", "seconds" or a whole "reader"."""
    photos, file = closet(tmp_path, labels)
    scripted = {item["photo"].encode(): cut(item["photo"]) for item in labels} | {
        name.encode(): value for name, value in (cuts or {}).items()
    }
    clock = Clock()
    cutter = Cutter(scripted, clock, 0.0)
    readers = {}

    def reader_for(model):
        own = (by_model or {}).get(model, {})
        answers = own.get("said", said or {})
        readers[model] = own.get("reader") or Reader(
            {name.encode(): value for name, value in answers.items()},
            clock,
            own.get("seconds", seconds),
        )
        return readers[model]

    chosen = [part for model in models for part in ("--model", model)]
    code = ev.main(
        ["--photos", str(photos), "--labels", str(file), *chosen, *extra],
        adapters=lambda: ev.Adapters(cutter, reader_for, shipping),
        clock=clock,
        minimum=minimum,
    )
    return code, cutter, readers


def line(output: str, start: str) -> str:
    return next(row for row in output.splitlines() if row.startswith(start))


def cells(output: str, model: str) -> dict[str, str]:
    """A model's row of the grid, by column."""
    head = re.split(r"\s{2,}", line(output, "model").strip())
    row = re.split(r"\s{2,}", line(output, f"{model} ").strip())
    return dict(zip(head, row, strict=True))


def test_every_target_met_exits_0(tmp_path, capsys):
    code, _, readers = run(tmp_path, [label(1), label(2)])

    out = capsys.readouterr().out
    assert code == 0
    assert len(readers[GPT].calls) == 2
    assert line(out, "usable cutout").endswith("met")
    assert "100%" in line(out, "usable cutout")
    assert "90%" in line(out, "usable cutout")
    assert "under 6 s" in line(out, "targets")
    assert cells(out, GPT) == {
        "model": GPT,
        "family": "100%",
        "type": "100%",
        "colour": "100%",
        "pattern": "n/a",
        "failed": "0 of 2",
        "read s": "1.0",
        "total s": "1.0",
        "per 100": "n/a",
        "verdict": "pass",
    }


@pytest.mark.parametrize(
    ("measure", "right", "met"),
    [
        ("usable cutout", 9, True),
        ("usable cutout", 8, False),
        ("family", 9, True),
        ("family", 8, False),
        ("type", 8, True),
        ("type", 7, False),
        ("colour", 9, True),
        ("colour", 8, False),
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
        if measure == "colour":
            cuts[name] = cut(name, "red")

    code, _, _ = run(tmp_path, labels, cuts=cuts, said=said)

    out = capsys.readouterr().out
    verdict = cells(out, GPT)["verdict"]
    assert (measure in verdict) is not met
    if measure == "usable cutout":
        assert line(out, "usable cutout").endswith(" met" if met else "MISSED")
    if measure in ("usable cutout", "colour"):
        assert code == (0 if met else 1)
    if measure == "family":
        # a wrong family is a wrong type too: 8 and 9 of 10 both pass 75%
        assert "type" not in verdict


def test_main_colour_needs_85_percent(tmp_path, capsys):
    labels = [label(n) for n in range(20)]
    cuts = {f"{n:02}.jpg": cut(f"{n:02}.jpg", "red") for n in range(3)}

    code, _, _ = run(tmp_path, labels, cuts=cuts)

    assert code == 0
    assert cells(capsys.readouterr().out, GPT)["colour"] == "85%"


@pytest.mark.parametrize(("seconds", "code"), [(3.9, 0), (4.0, 1)])
def test_the_median_of_cut_and_read_must_be_under_6_seconds(
    tmp_path, capsys, seconds, code
):
    photos, file = closet(tmp_path, [label(1)])
    clock = Clock()
    cutter = Cutter({b"01.jpg": cut("01.jpg")}, clock, 2.0)
    reader = Reader({}, clock, seconds)

    got = ev.main(
        ["--photos", str(photos), "--labels", str(file), "--model", GPT],
        adapters=lambda: ev.Adapters(cutter, lambda _: reader, GPT),
        clock=clock,
        minimum=1,
    )

    row = cells(capsys.readouterr().out, GPT)
    assert got == code
    assert row["read s"] == f"{seconds:.1f}"
    assert row["total s"] == f"{2 + seconds:.1f}"


def test_the_default_grid_is_the_four_models_on_the_same_picture(tmp_path, capsys):
    code, cutter, readers = run(tmp_path, [label(1), label(2)], models=())

    out = capsys.readouterr().out
    assert code == 0
    assert list(readers) == list(MODELS)
    # each photo is cut once
    assert len(cutter.calls) == 2
    for reader in readers.values():
        assert reader.calls == [b"01.jpg", b"02.jpg"]
    assert [row.split()[0] for row in out.splitlines() if "/" in row.split(" ")[0]] == [
        *MODELS
    ]
    assert out.index("usable cutout") < out.index("model ")


def test_model_replaces_the_list_and_names_each_model_once(tmp_path):
    _, _, readers = run(tmp_path, [label(1)], models=(GPT, QWEN, GPT))

    assert list(readers) == [GPT, QWEN]
    assert readers[GPT].calls == [b"01.jpg"]


class Rejected(Exception):
    """A host refusing the strict schema."""


class RejectingChat:
    def with_structured_output(self, schema, *, method, strict):
        assert (schema, method, strict) == (SCHEMA, "json_schema", True)
        return self

    async def ainvoke(self, messages):
        raise Rejected("secret detail")


def test_a_model_its_host_rejects_fails_alone_and_names_the_error(tmp_path, capsys):
    rejecting = GatewayGarmentReader(RejectingChat, timeout=5)

    code, _, readers = run(
        tmp_path,
        [label(1), label(2)],
        models=(GLM, GPT),
        by_model={GLM: {"reader": rejecting}},
    )

    out = capsys.readouterr().out
    assert code == 0
    row = cells(out, GLM)
    assert row["failed"] == "2 of 2"
    assert (row["family"], row["type"]) == ("0%", "0%")
    assert (row["read s"], row["total s"]) == ("n/a", "n/a")
    for measure in ("family", "type", "median"):
        assert measure in row["verdict"]
    assert f"{GLM}: failed reads: Rejected (2)" in out
    assert "secret detail" not in out
    assert cells(out, GPT)["verdict"] == "pass"
    assert len(readers[GPT].calls) == 2


def test_an_answer_that_names_nothing_is_a_failed_read(tmp_path, capsys):
    said = {"01.jpg": words(None, None, "plain")}

    code, _, _ = run(
        tmp_path,
        [label(1, pattern="plain"), label(2)],
        said=said,
        by_model={GPT: {"seconds": {b"01.jpg": 1, b"02.jpg": 5}, "said": said}},
    )

    out = capsys.readouterr().out
    row = cells(out, GPT)
    assert code == 1
    assert row["failed"] == "1 of 2"
    assert row["pattern"] == "0%"
    assert row["read s"] == "5.0"
    assert "UnusableAnswer (1)" in out


@pytest.mark.parametrize(("shipping", "code"), [(GPT, 0), (GLM, 1)])
def test_the_exit_code_judges_the_model_in_the_settings(tmp_path, shipping, code):
    got, _, _ = run(
        tmp_path,
        [label(1)],
        models=(GPT, GLM),
        shipping=shipping,
        by_model={GLM: {"said": {"01.jpg": RuntimeError()}}},
    )

    assert got == code


def test_a_shipping_model_outside_the_grid_is_said_and_exits_2(tmp_path, capsys):
    code, _, _ = run(tmp_path, [label(1)], models=(GLM,))

    out, err = capsys.readouterr()
    assert code == 2
    assert cells(out, GLM)["verdict"] == "pass"
    assert GPT in err
    assert "not in the grid" in err


def test_the_pattern_is_scored_over_the_photos_that_label_it(tmp_path, capsys):
    labels = [
        label(1, pattern="striped"),
        label(2, pattern="plain"),
        label(3),
        label(4, pattern="plain"),
    ]
    said = {
        "01.jpg": words("t_shirt", "top", "striped"),
        "02.jpg": words("t_shirt", "top", "dotted"),
        "03.jpg": words("t_shirt", "top", "floral"),
    }

    # the refused photo's pattern is a miss
    run(tmp_path, labels, said=said, cuts={"04.jpg": NeedsRetake("person")})

    out = capsys.readouterr().out
    assert cells(out, GPT)["pattern"] == "33%"
    assert "02.jpg: pattern dotted, labelled plain" in out


def answered(cost=None, finish="stop") -> httpx.Response:
    """A chat completion as the Gateway sends it."""
    content = {
        "family": "top",
        "type": "t_shirt",
        "pattern": None,
        "details": [],
        "material": None,
    }
    usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
    if cost is not None:
        usage["cost"] = cost
    return httpx.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": GPT,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {"role": "assistant", "content": json.dumps(content)},
                }
            ],
            "usage": usage,
        },
    )


def over_http(*replies) -> GatewayGarmentReader:
    """The real reader and ChatOpenAI; the transport gives each reply in turn,
    then repeats the last."""
    left = list(replies)

    def handle(request):
        reply = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    chats = GatewayChats(
        base_url="https://gateway.invalid/v1",
        model=GPT,
        api_key="k",
        timeout=5,
        http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    return GatewayGarmentReader(chats, timeout=5)


def priced(tmp_path, capsys, *replies) -> tuple[int, str]:
    code, _, _ = run(
        tmp_path,
        [label(1), label(2)],
        by_model={GPT: {"reader": over_http(*replies)}},
    )
    return code, capsys.readouterr().out


@pytest.mark.parametrize(
    ("replies", "shown"),
    [
        ((answered(0.0004), answered(0.0002)), "0.0300 (2/2)"),
        # a reply cut at the token cap raises before the cost is counted
        ((answered(0.0004), answered(0.9, "length")), "0.0400 (1/2)"),
        ((answered(0.0004), httpx.ReadTimeout("slow")), "0.0400 (1/2)"),
        ((answered(0), answered(0)), "0.0000 (2/2)"),
        ((answered(), answered()), "n/a"),
    ],
)
def test_the_cost_of_100_photos_says_how_many_calls_it_priced(
    tmp_path, capsys, replies, shown
):
    _, out = priced(tmp_path, capsys, *replies)

    assert cells(out, GPT)["per 100"] == shown
    assert "may still be billed" in line(out, "per 100:")


def test_a_reply_cut_at_the_token_cap_is_a_failed_read(tmp_path, capsys):
    _, out = priced(tmp_path, capsys, answered(0.0004), answered(0.9, "length"))

    assert cells(out, GPT)["failed"] == "1 of 2"
    assert "LengthFinishReasonError (1)" in out


@pytest.mark.parametrize(
    ("reply", "error", "code"),
    [
        (httpx.Response(401, json={}), "AuthenticationError", 2),
        (httpx.Response(403, json={}), "PermissionDeniedError", 2),
        (httpx.ConnectError("no route"), "OpenAIConnectionError", 2),
        # the model's host refusing the request is the model's result
        (httpx.Response(400, json={}), "OpenAIInvalidRequestError", 1),
        # slowness is the model's too
        (httpx.ReadTimeout("slow"), "OpenAITimeoutError", 1),
    ],
)
def test_reads_that_never_reached_the_model_could_not_run(
    tmp_path, capsys, reply, error, code
):
    got, out = priced(tmp_path, capsys, reply)

    assert f"{error} (2)" in out
    assert got == code


def test_one_read_that_reached_the_model_gives_a_verdict(tmp_path, capsys):
    code, _ = priced(tmp_path, capsys, answered(), httpx.Response(401, json={}))

    assert code == 1


def test_each_model_gets_the_real_reader_with_zero_data_retention():
    settings = Settings(_env_file=None, gateway_api_key="key")
    reader_for = ev._reader_for(settings)

    for model in MODELS:
        reader = reader_for(model)
        chat = reader._chats()
        assert isinstance(reader, GatewayGarmentReader)
        assert chat.model_name == model
        assert chat.extra_body == {
            "providerOptions": {"gateway": {"zeroDataRetention": True}}
        }


def test_a_refused_photo_counts_against_every_target(tmp_path, capsys):
    cuts = {"01.jpg": NeedsRetake("too_alike")}

    code, _, readers = run(tmp_path, [label(1)], cuts=cuts, models=(GPT, GLM))

    out = capsys.readouterr().out
    assert code == 1
    assert readers[GPT].calls == readers[GLM].calls == []
    assert "0%" in line(out, "usable cutout")
    for model in (GPT, GLM):
        row = cells(out, model)
        assert (row["family"], row["type"], row["colour"]) == ("0%", "0%", "0%")
    assert out.count("01.jpg: refused (too_alike)") == 1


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
    assert cells(out, GPT)["colour"] == "100%"
    assert cells(out, GPT)["type"] == "0%"
    assert "01.jpg: failed read (RuntimeError)" in out
    assert "secret detail" not in out


def test_a_print_is_cut_with_the_person_check_off(tmp_path):
    _, cutter, _ = run(tmp_path, [label(1, is_print=True), label(2)])

    assert [allow for _, allow in cutter.calls] == [True, False]


def test_cut_only_writes_the_cutouts_and_calls_no_model(tmp_path):
    out = tmp_path / "cutouts"

    code, _, readers = run(
        tmp_path, [label(1)], extra=("--cut-only", "--cutouts", str(out))
    )

    assert code == 0
    assert readers == {}
    assert (out / "01.jpg.jpg").read_bytes() == b"01.jpg"


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "kilt"},
        {"colour": "mauve"},
        {"color": "navy"},
        {"pattern": "paisley"},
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


def _fakes(cutter=None):
    reader = FakeGarmentReader()
    return ev.Adapters(cutter or FakeGarmentCutter(), lambda _: reader, GPT)


@pytest.mark.parametrize("flag", ["--photos", "--labels", "--cutouts"])
def test_nothing_of_the_test_set_may_live_in_the_repository(tmp_path, flag):
    photos, file = closet(tmp_path, [label(1)])
    paths = {"--photos": photos, "--labels": file, "--cutouts": tmp_path / "c"}
    paths[flag] = ROOT / "scripts" / "nothing"

    with pytest.raises(SystemExit) as stop:
        ev.main(
            [str(part) for pair in paths.items() for part in pair],
            adapters=_fakes,
            minimum=1,
        )

    assert stop.value.code == 2


def test_a_missing_photo_stops_before_anything_is_read(tmp_path):
    photos, file = closet(tmp_path, [label(1)])
    (photos / "01.jpg").unlink()

    with pytest.raises(SystemExit) as stop:
        ev.main(
            ["--photos", str(photos), "--labels", str(file)],
            adapters=_fakes,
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
            adapters=lambda: _fakes(FakeGarmentCutter(scripted)),
            clock=lambda: 0.0,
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
            adapters=_fakes,
            minimum=1,
        )

    assert stop.value.code == 2


def test_the_median_counts_successful_reads_only(tmp_path, capsys):
    # one slow read, and two photos that read nothing quickly
    run(
        tmp_path,
        [label(n) for n in range(3)],
        cuts={"01.jpg": NeedsRetake("person")},
        by_model={
            GPT: {
                "seconds": {b"00.jpg": 7, b"02.jpg": 1},
                "said": {"02.jpg": RuntimeError()},
            }
        },
    )

    row = cells(capsys.readouterr().out, GPT)
    assert (row["read s"], row["total s"]) == ("7.0", "7.0")
    assert "median" in row["verdict"]


def test_no_successful_read_misses_the_time_target(tmp_path, capsys):
    code, _, _ = run(tmp_path, [label(1)], said={"01.jpg": RuntimeError()})

    row = cells(capsys.readouterr().out, GPT)
    assert code == 1
    assert row["total s"] == "n/a"
    assert "median" in row["verdict"]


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
