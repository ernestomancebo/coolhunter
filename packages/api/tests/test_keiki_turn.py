"""TurnProcessor: accept rules, the reply sequence, failures and the single completion."""

import asyncio
import io
from pathlib import Path

import pytest
import structlog.testing
from coolhunter_api.entrypoints.keiki_reply import ACK, FAILURES, HELP, format_result
from coolhunter_api.entrypoints.keiki_turn import KeikiTurn, TurnProcessor
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.infrastructure.keiki import KeikiClient, KeikiError
from coolhunter_api.platform.errors import SearchCapExhausted
from coolhunter_api.platform.settings import Settings
from fakeredis import FakeAsyncRedis
from PIL import Image

TURN_URL = "https://onkeiki.com/api/turns/t1"
ATTACHMENT_URL = "https://onkeiki.com/files/a.png?sig=placeholder-sig"
TOKEN = "placeholder-token"
CONVERSATION = "placeholder-conversation"
GARMENT_ID = "g1"
_BOX = {"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}


def png(size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def response():
    return MatchResponse.model_validate(
        {
            "people": [],
            "unassigned": [
                {
                    "id": GARMENT_ID,
                    "class": "coat",
                    "score": 0.9,
                    "box": _BOX,
                    "polygon": [],
                    "region": "upper",
                    "association": {
                        "status": "unassigned",
                        "share": 0.0,
                        "reason": "x",
                    },
                    "description": "red coat",
                    "matches": [],
                }
            ],
            "notes": [],
            "versions": {
                "segmenter": "s",
                "embedders": [],
                "vlm_model": "v",
                "search_engine": "e",
            },
        }
    )


class FakeClient(KeikiClient):
    def __init__(self, data=None, fail_send_at=(), fail_complete=False):
        super().__init__(None, ("onkeiki.com",))
        self.data = png() if data is None else data
        self.sent = []
        self.completed = []
        self.downloads = []
        self.fail_send_at = set(fail_send_at)
        self.fail_complete = fail_complete

    async def download(self, url, max_bytes):
        self.downloads.append(url)
        return self.data

    async def send_message(self, turn_url, token, text, key):
        index = len(self.sent)
        self.sent.append((text, key))
        if index in self.fail_send_at:
            raise KeikiError

    async def complete(self, turn_url, token, status, error=None):
        self.completed.append((status, error))
        if self.fail_complete:
            raise KeikiError


def turn(attachments=None, conversation=CONVERSATION, turn_id="t1", url=TURN_URL):
    if attachments is None:
        attachments = [
            {"id": "a1", "mimeType": "image/png", "size": 100, "url": ATTACHMENT_URL}
        ]
    return KeikiTurn.model_validate(
        {
            "turnId": turn_id,
            "conversationId": conversation,
            "keiki": {"turnUrl": url},
            "messages": [{"text": "hi", "attachments": attachments}],
        }
    )


def settings(**over):
    base = {"keiki_conversation_id": CONVERSATION, "keiki_turn_timeout_seconds": 5}
    return Settings(_env_file=None, **(base | over))


def make(client=None, runner=None, redis=None, **over):
    async def ok(photo):
        return response()

    client = client or FakeClient()
    return client, TurnProcessor(
        client, runner or ok, redis or FakeAsyncRedis(), settings(**over)
    )


def process(proc, t=None):
    return asyncio.run(proc.process(t or turn(), TOKEN))


def test_payload_flattens_turn_url_and_aliases():
    t = turn(turn_id="abc")
    assert t.turn_id == "abc"
    assert t.turn_url == TURN_URL
    assert t.held_back is False
    assert t.messages[0].attachments[0].mime_type == "image/png"


def test_image_turn_sends_ack_then_result_and_completes():
    client, proc = make()
    process(proc)
    assert client.sent == [
        (ACK, "t1:ack"),
        (format_result(response()), "t1:result"),
    ]
    assert client.completed == [("completed", None)]


HEIC = (Path(__file__).parent / "fixtures" / "plain.heic").read_bytes()


@pytest.mark.parametrize("mime", ["image/heic", "image/heif"])
def test_heic_turn_sends_ack_then_result_and_completes(mime):
    client = FakeClient(data=HEIC)
    _, proc = make(client=client)
    process(proc, turn([_att(mime)]))
    assert client.sent == [
        (ACK, "t1:ack"),
        (format_result(response()), "t1:result"),
    ]
    assert client.completed == [("completed", None)]


@pytest.mark.parametrize("mime", ["image/heic-sequence", "image/heif-sequence"])
def test_heic_sequences_get_help(mime):
    client, proc = make()
    process(proc, turn([_att(mime)]))
    assert client.sent == [(HELP, "t1:result")]
    assert client.downloads == []


@pytest.mark.parametrize(
    "attachments",
    [
        [],
        [
            {"id": "a", "mimeType": "image/png", "size": 1, "url": ATTACHMENT_URL},
            {"id": "b", "mimeType": "image/png", "size": 1, "url": ATTACHMENT_URL},
        ],
        [{"id": "a", "mimeType": "application/pdf", "size": 1, "url": ATTACHMENT_URL}],
    ],
)
def test_other_attachments_get_help(attachments):
    client, proc = make()
    process(proc, turn(attachments))
    assert client.sent == [(HELP, "t1:result")]
    assert client.completed == [("completed", None)]
    assert client.downloads == []


def _att(mime, i="a"):
    return {"id": i, "mimeType": mime, "size": 1, "url": ATTACHMENT_URL}


@pytest.mark.parametrize(
    ("attachments", "expected"),
    [
        ([], {"attachments": 0, "mime_types": [], "reason": "no-attachment"}),
        (
            [_att("image/png", "a"), _att("image/jpeg", "b")],
            {
                "attachments": 2,
                "mime_types": ["image/jpeg", "image/png"],
                "reason": "several-attachments",
            },
        ),
        (
            [_att("image/heic-sequence")],
            {
                "attachments": 1,
                "mime_types": ["image/heic-sequence"],
                "reason": "unsupported-type",
            },
        ),
        (
            [{"id": "a", "size": 1, "url": ATTACHMENT_URL}],
            {"attachments": 1, "mime_types": ["none"], "reason": "unsupported-type"},
        ),
    ],
)
def test_help_turn_logs_a_slug_only_diagnostic(attachments, expected):
    _, proc = make()
    with structlog.testing.capture_logs() as logs:
        process(proc, turn(attachments))
    events = [e for e in logs if e["event"] == "keiki_help"]
    assert events == [
        {"event": "keiki_help", "log_level": "info", "messages": 1} | expected
    ]
    for secret in (TOKEN, CONVERSATION, ATTACHMENT_URL, TURN_URL):
        assert secret not in str(events)


def test_help_diagnostic_clamps_mime_strings_and_list():
    long = "x" * 100
    attachments = [_att(f"m{i}") for i in range(7)] + [_att(long)]
    _, proc = make()
    with structlog.testing.capture_logs() as logs:
        process(proc, turn(attachments))
    (event,) = [e for e in logs if e["event"] == "keiki_help"]
    assert event["attachments"] == 8
    assert len(event["mime_types"]) == 5
    assert all(len(m) <= 40 for m in event["mime_types"])


def test_image_turn_logs_no_help_diagnostic():
    _, proc = make()
    with structlog.testing.capture_logs() as logs:
        process(proc)
    assert not [e for e in logs if e["event"] == "keiki_help"]


def test_attachment_host_not_allowed_fails_without_download():
    bad = [
        {"id": "a", "mimeType": "image/png", "size": 1, "url": "https://evil.test/a"}
    ]
    client, proc = make()
    process(proc, turn(bad))
    assert [text for text, _ in client.sent] == [FAILURES["error"]]
    assert client.completed == [("failed", "error")]
    assert client.downloads == []


@pytest.mark.parametrize(
    ("data", "over"),
    [
        (png(), {"upload_max_bytes": 10}),
        (b"not an image at all", {}),
        (png((100, 100)), {"upload_max_pixels": 100}),
    ],
)
def test_bad_photos_fail(data, over):
    client, proc = make(FakeClient(data), **over)
    process(proc)
    assert [text for text, _ in client.sent] == [ACK, FAILURES["error"]]
    assert client.completed == [("failed", "error")]


def test_quota_exhausted():
    async def runner(photo):
        raise SearchCapExhausted

    client, proc = make(runner=runner)
    process(proc)
    assert client.sent[-1][0] == FAILURES["quota"]
    assert client.completed == [("failed", "quota")]


def test_runner_error_is_generic_and_not_logged():
    async def runner(photo):
        raise RuntimeError("secret description")

    client, proc = make(runner=runner)
    with structlog.testing.capture_logs() as logs:
        process(proc)
    assert client.sent[-1][0] == FAILURES["error"]
    assert client.completed == [("failed", "error")]
    summary = [e for e in logs if e["event"] == "keiki_turn"]
    assert len(summary) == 1
    assert summary[0]["outcome"] == "error" and summary[0]["elapsed"] >= 0
    assert "secret description" not in str(logs)
    for secret in (TOKEN, CONVERSATION, ATTACHMENT_URL, TURN_URL):
        assert secret not in str(logs)


def test_completed_turn_logs_one_outcome_line():
    _, proc = make()
    with structlog.testing.capture_logs() as logs:
        process(proc)
    assert [(e["event"], e["outcome"]) for e in logs] == [("keiki_turn", "completed")]


def test_timeout():
    async def runner(photo):
        await asyncio.sleep(5)

    client, proc = make(runner=runner, keiki_turn_timeout_seconds=0.05)
    process(proc)
    assert client.sent[-1][0] == FAILURES["timeout"]
    assert client.completed == [("failed", "timeout")]


def test_cancellation_propagates_without_completing():
    async def go():
        entered = asyncio.Event()

        async def runner(photo):
            entered.set()
            await asyncio.sleep(5)

        client, proc = make(runner=runner)
        task = asyncio.create_task(proc.process(turn(), TOKEN))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return client

    assert asyncio.run(go()).completed == []


def test_ack_failure_does_not_stop_the_result():
    client, proc = make(FakeClient(fail_send_at={0}))
    process(proc)
    assert [key for _, key in client.sent] == ["t1:ack", "t1:result"]
    assert client.completed == [("completed", None)]


def test_complete_failure_is_swallowed_and_logged_as_slug():
    client, proc = make(FakeClient(fail_complete=True))
    with structlog.testing.capture_logs() as logs:
        process(proc)
    assert len(client.completed) == 1
    assert "keiki_complete_failed" in [e["event"] for e in logs]
    assert TURN_URL not in str(logs)


def test_runs_are_serialised():
    state = {"inside": 0, "peak": 0}

    async def runner(photo):
        state["inside"] += 1
        state["peak"] = max(state["peak"], state["inside"])
        await asyncio.sleep(0.02)
        state["inside"] -= 1
        return response()

    async def go():
        client, proc = make(runner=runner)
        await asyncio.gather(
            proc.process(turn(turn_id="a"), TOKEN),
            proc.process(turn(turn_id="b"), TOKEN),
        )
        return client

    client = asyncio.run(go())
    assert state["peak"] == 1
    assert len(client.completed) == 2


def test_accept_dedupes():
    async def go():
        _, proc = make()
        return [await proc.accept(turn(), TOKEN), await proc.accept(turn(), TOKEN)]

    assert asyncio.run(go()) == [True, False]


def test_other_conversation_is_refused_silently(capsys):
    client, proc = make()
    assert asyncio.run(proc.accept(turn(conversation="someone-else"), TOKEN)) is False
    assert client.sent == [] and client.completed == []
    assert "someone-else" not in capsys.readouterr().out


def test_turn_url_off_host_is_refused():
    _, proc = make()
    assert asyncio.run(proc.accept(turn(url="https://evil.test/t"), TOKEN)) is False


def test_pairing_prints_the_id_once(capsys):
    async def go():
        _, proc = make(keiki_conversation_id=None, keiki_pairing=True)
        return [
            await proc.accept(turn(turn_id="a"), TOKEN),
            await proc.accept(turn(turn_id="b"), TOKEN),
        ]

    assert asyncio.run(go()) == [False, False]
    assert capsys.readouterr().out.count(CONVERSATION) == 1


def test_no_conversation_and_no_pairing_refuses(capsys):
    _, proc = make(keiki_conversation_id=None)
    with structlog.testing.capture_logs():
        assert asyncio.run(proc.accept(turn(), TOKEN)) is False
    assert capsys.readouterr().out == ""


def raw(**over):
    base = {
        "turnId": "t1",
        "conversationId": CONVERSATION,
        "keiki": {"turnUrl": TURN_URL},
        "messages": [],
    }
    return base | over


@pytest.mark.parametrize(
    "payload",
    [
        raw(messages=None),
        raw(messages=[{"attachments": None}]),
        raw(messages=[{"attachments": [{"mimeType": "image/png"}]}]),
        raw(messages=[{"attachments": [{"mimeType": None, "url": ATTACHMENT_URL}]}]),
        raw(
            messages=[
                {
                    "attachments": [
                        {"mimeType": "image/png", "size": None, "url": ATTACHMENT_URL}
                    ]
                }
            ]
        ),
        raw(
            messages=[
                {
                    "attachments": [
                        {"mimeType": "image/png", "size": 1.5, "url": ATTACHMENT_URL}
                    ]
                }
            ]
        ),
        raw(messages=["x", None, 3, {"attachments": [None, "x", 7]}]),
        raw(messages="nope"),
        raw(heldBack="yes"),
        raw(messages=[{} for _ in range(10_000)]),
        raw(messages=[{"attachments": [{"url": 5, "mimeType": 5, "id": [1]}]}]),
        raw(turnId=12, conversationId=34),
    ],
)
def test_odd_payloads_validate_and_are_answered(payload):
    client, proc = make(keiki_conversation_id=str(payload["conversationId"]))
    t = KeikiTurn.model_validate(payload)
    process(proc, t)
    assert len(client.completed) == 1
    assert client.sent


def test_int_ids_become_strings():
    t = KeikiTurn.model_validate(raw(turnId=12, conversationId=34))
    assert (t.turn_id, t.conversation_id) == ("12", "34")


def test_attachment_without_url_is_an_error_failure():
    t = KeikiTurn.model_validate(
        raw(messages=[{"attachments": [{"mimeType": "image/png"}]}])
    )
    client, proc = make()
    process(proc, t)
    assert client.completed == [("failed", "error")]
    assert client.downloads == []


@pytest.mark.parametrize(
    "payload",
    [
        {"conversationId": CONVERSATION, "keiki": {"turnUrl": TURN_URL}},
        {"turnId": "t1", "conversationId": CONVERSATION},
        {"turnId": "t1", "conversationId": CONVERSATION, "keiki": None},
        {
            "turnId": None,
            "conversationId": CONVERSATION,
            "keiki": {"turnUrl": TURN_URL},
        },
        "not an object",
    ],
)
def test_unanswerable_turns_raise_validation_error(payload):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        KeikiTurn.model_validate(payload)


def test_failure_text_send_raising_still_completes_once():
    async def runner(photo):
        raise RuntimeError("x")

    client, proc = make(FakeClient(fail_send_at={0, 1}), runner=runner)
    process(proc)
    assert client.completed == [("failed", "error")]


def test_result_send_failure_uses_error_key_and_fails():
    client, proc = make(FakeClient(fail_send_at={1}))
    process(proc)
    assert client.sent == [
        (ACK, "t1:ack"),
        (format_result(response()), "t1:result"),
        (FAILURES["error"], "t1:error"),
    ]
    assert client.completed == [("failed", "error")]


def test_help_send_failure_fails_the_turn():
    client, proc = make(FakeClient(fail_send_at={0}))
    process(proc, turn([]))
    assert client.sent == [(HELP, "t1:result"), (FAILURES["error"], "t1:error")]
    assert client.completed == [("failed", "error")]


def test_redis_outage_in_accept_refuses_and_logs_slug():
    class Down:
        async def set(self, *args, **kwargs):
            raise ConnectionError(f"down {CONVERSATION} {TURN_URL}")

    _, proc = make(redis=Down())
    with structlog.testing.capture_logs() as logs:
        assert asyncio.run(proc.accept(turn(), TOKEN)) is False
    assert [e["event"] for e in logs] == ["keiki_dedupe_failed"]
    assert CONVERSATION not in str(logs) and TURN_URL not in str(logs)


def refusals(proc, *turns):
    async def go():
        return [await proc.accept(t, TOKEN) for t in turns]

    with structlog.testing.capture_logs() as logs:
        results = asyncio.run(go())
    return results, logs


def test_every_refusal_logs_one_slug_only_line():
    _, other = make()
    _, host = make()
    _, dup = make()
    _, unpaired = make(keiki_conversation_id=None)
    cases = {
        "conversation": refusals(other, turn(conversation="someone-else")),
        "host": refusals(host, turn(url="https://evil.test/t")),
        "duplicate": refusals(dup, turn(), turn()),
        "unpaired": refusals(unpaired, turn()),
    }
    for reason, (results, logs) in cases.items():
        assert results[-1] is False
        last = logs[-1]
        assert {k: v for k, v in last.items() if k != "log_level"} == {
            "event": "keiki_turn",
            "outcome": "ignored",
            "reason": reason,
        }
        assert len(logs) == 1
        for secret in (CONVERSATION, "someone-else", TURN_URL, "evil.test", "t1"):
            assert secret not in str(logs)


def test_closing_sends_are_bounded_when_the_client_hangs(monkeypatch):
    from coolhunter_api.entrypoints import keiki_turn as module

    monkeypatch.setattr(module, "_CLOSE_SECONDS", 0.05)

    class Hanging(FakeClient):
        async def send_message(self, turn_url, token, text, key):
            if key.endswith((":error", ":result")):
                await asyncio.sleep(30)
            await super().send_message(turn_url, token, text, key)

        async def complete(self, turn_url, token, status, error=None):
            await asyncio.sleep(30)

    async def runner(photo):
        raise RuntimeError("x")

    _, proc = make(Hanging(), runner=runner)
    with structlog.testing.capture_logs() as logs:
        asyncio.run(asyncio.wait_for(proc.process(turn(), TOKEN), 5))
    events = [e["event"] for e in logs]
    assert "keiki_close_timeout" in events
    assert TURN_URL not in str(logs)


def test_timeout_while_waiting_for_the_lock():
    release = asyncio.Event()
    calls = []

    async def runner(photo):
        calls.append(1)
        await release.wait()
        return response()

    async def go():
        first_client, first = make(runner=runner)
        second_client, second = make(runner=runner, keiki_turn_timeout_seconds=0.05)
        second._lock = first._lock
        task = asyncio.create_task(first.process(turn(turn_id="a"), TOKEN))
        await asyncio.sleep(0.01)
        await second.process(turn(turn_id="b"), TOKEN)
        release.set()
        await task
        return first_client, second_client

    first_client, second_client = asyncio.run(go())
    assert second_client.sent[-1][0] == FAILURES["timeout"]
    assert second_client.completed == [("failed", "timeout")]
    assert first_client.completed == [("completed", None)]
    assert len(calls) == 1
