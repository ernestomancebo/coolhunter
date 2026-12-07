"""POST /keiki/turn, the tunnel guard and the lifespan wiring."""

import asyncio
import hashlib
import hmac
import io
import json
import time
from datetime import UTC, datetime

import fakeredis
import httpx
import pytest
import structlog.testing
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.entrypoints.api import create_app
from coolhunter_api.entrypoints.keiki_reply import ACK
from coolhunter_api.infrastructure.keiki import KeikiClient
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryConversationStore,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_listing,
)
from dependency_injector import providers
from PIL import Image

SECRET = "placeholder-secret"
TOKEN = "placeholder-token"
TURN = {
    "turnId": "t1",
    "conversationId": "c1",
    "keiki": {"turnUrl": "https://onkeiki.com/api/turns/t1"},
    "messages": [],
}


class StartableQuota(InMemoryQuotaStore):
    async def start(self):
        pass

    async def close(self):
        pass


def png(size=(64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (9, 9, 9)).save(buffer, "PNG")
    return buffer.getvalue()


def make_container(fake, **settings):
    clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
    container = ApplicationContainer()
    container.platform.settings.override(Settings(_env_file=None, **settings))
    container.adapters.finder.override(FakeGarmentFinder(fake_finding(fake, 1, 2, 1)))
    container.adapters.describer.override(FakeDescriber(default="a red coat"))
    listings = tuple(fake_listing(fake, i) for i in (1, 2))
    container.adapters.shopping_search.override(FakeShoppingSearch(default=listings))
    container.adapters.thumbnail_fetcher.override(
        FakeThumbnailFetcher({x.thumbnail_url: fake.binary(32) for x in listings})
    )
    container.adapters.embedders.override([FakeEmbedder()])
    container.adapters.refiner.override(FakeRefiner())
    container.adapters.cache.override(InMemoryCache(clock))
    container.adapters.crop_store.override(InMemoryCropStore(clock))
    container.adapters.quota_store.override(StartableQuota())
    container.adapters.conversation_store.override(InMemoryConversationStore())
    container.adapters.redis_client.override(
        providers.Object(fakeredis.FakeAsyncRedis())
    )
    return container


class Recorder:
    def __init__(self, accept=True, block=False):
        self.calls, self.processed = [], []
        self.accept_result, self.block = accept, block
        self.cancelled = False

    async def accept(self, turn, token):
        self.calls.append((turn, token))
        return self.accept_result

    async def process(self, turn, token):
        self.processed.append((turn, token))
        if self.block:
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                self.cancelled = True
                raise


def sign(body: bytes, ts=None, secret=SECRET) -> str:
    ts = str(int(time.time()) if ts is None else ts)
    digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256)
    return f"t={ts},v1={digest.hexdigest()}"


def serve(fake, requests, recorder=None, **settings):
    """Run the requests against one live app; returns (responses, recorder, app)."""
    settings.setdefault("keiki_enabled", True)
    settings.setdefault("keiki_signing_secret", SECRET)
    container = make_container(fake, **settings)
    recorder = recorder or Recorder()

    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            if hasattr(app.state, "keiki_processor"):
                app.state.keiki_processor = recorder
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://t"
            ) as client:
                out = [await client.request(*r[:2], **r[2]) for r in requests]
                await asyncio.sleep(0.05)
                return out, app

    out, app = asyncio.run(run())
    return out, recorder, app


def turn_request(body=None, headers=None, sig=True):
    raw = json.dumps(TURN).encode() if body is None else body
    h = {"Keiki-Turn-Token": TOKEN}
    if sig:
        h["Keiki-Signature"] = sign(raw)
    h.update(headers or {})
    return ("POST", "/keiki/turn", {"content": raw, "headers": h})


def one(fake, request, **kw):
    (response,), recorder, _ = serve(fake, [request], **kw)
    return response, recorder


def test_disabled_is_404(clean_env, fake):
    response, _ = one(fake, turn_request(), keiki_enabled=False)

    assert response.status_code == 404


def test_signed_turn_is_202_and_processed(clean_env, fake):
    response, rec = one(fake, turn_request())

    assert response.status_code == 202
    assert response.json() == {}
    assert len(rec.calls) == 1
    turn, token = rec.calls[0]
    assert turn.turn_id == "t1" and token == TOKEN
    assert len(rec.processed) == 1


def test_declined_turn_is_still_202_and_not_processed(clean_env, fake):
    (response,), rec, _ = serve(fake, [turn_request()], Recorder(accept=False))

    assert response.status_code == 202
    assert response.json() == {}
    assert rec.processed == []


def test_wrong_signature_is_401(clean_env, fake):
    request = turn_request(headers={"Keiki-Signature": sign(b"{}")})
    response, rec = one(fake, request)

    assert response.status_code == 401
    assert response.json()["detail"] == ""
    assert rec.calls == []


def test_missing_signature_is_401(clean_env, fake):
    response, rec = one(fake, turn_request(sig=False))

    assert response.status_code == 401
    assert rec.calls == []


def test_replayed_timestamp_is_401(clean_env, fake):
    raw = json.dumps(TURN).encode()
    old = sign(raw, ts=int(time.time()) - 3600)
    response, rec = one(fake, turn_request(raw, {"Keiki-Signature": old}))

    assert response.status_code == 401
    assert rec.calls == []


def test_oversize_body_is_413_before_verification(clean_env, fake):
    raw = b"x" * (256 * 1024 + 1)
    response, rec = one(fake, turn_request(raw, sig=False))

    assert response.status_code == 413
    assert rec.calls == []


def test_oversize_chunked_body_is_413(clean_env, fake):
    async def chunks():
        for _ in range(5):
            yield b"x" * (64 * 1024)

    request = ("POST", "/keiki/turn", {"content": chunks(), "headers": {}})
    response, rec = one(fake, request)

    assert response.status_code == 413
    assert rec.calls == []


def test_bad_json_with_valid_signature_is_422_without_echo(clean_env, fake):
    raw = b'{"turnId": "secret-text", '
    response, rec = one(fake, turn_request(raw))

    assert response.status_code == 422
    assert "secret-text" not in response.text
    assert rec.calls == []


def test_wrong_shape_is_422_without_echo(clean_env, fake):
    raw = json.dumps({"turnId": ["secret-text"]}).encode()
    response, rec = one(fake, turn_request(raw))

    assert response.status_code == 422
    assert "secret-text" not in response.text
    assert "input" not in response.json()
    assert rec.calls == []


def test_missing_token_is_401(clean_env, fake):
    raw = json.dumps(TURN).encode()
    request = ("POST", "/keiki/turn", {"content": raw, "headers": {
        "Keiki-Signature": sign(raw)}})  # fmt: skip
    response, rec = one(fake, request)

    assert response.status_code == 401
    assert rec.calls == []


def test_token_is_never_in_a_response(clean_env, fake):
    for request in (turn_request(), turn_request(sig=False)):
        response, _ = one(fake, request)
        assert TOKEN not in response.text
        assert TOKEN not in str(response.headers)


@pytest.mark.parametrize("path", ["/", "/healthz"])
def test_tunnel_blocks_other_paths(clean_env, fake, path):
    for header in ({"Cf-Ray": "x"}, {"Cf-Connecting-Ip": "1.2.3.4"}):
        response, _ = one(fake, ("GET", path, {"headers": header}))
        assert response.status_code == 404
        assert response.json()["detail"] == ""
    response, _ = one(fake, ("GET", path, {}))
    assert response.status_code == 200


def test_tunnel_blocks_match_but_not_without_header(clean_env, fake):
    files = {"files": {"photo": ("a.png", png(), "image/png")}}
    blocked, _ = one(fake, ("POST", "/v1/match", {**files, "headers": {"Cf-Ray": "x"}}))
    open_, _ = one(fake, ("POST", "/v1/match", files))

    assert blocked.status_code == 404
    assert open_.status_code == 200


def test_keiki_turn_works_through_the_tunnel(clean_env, fake):
    response, rec = one(fake, turn_request(headers={"Cf-Ray": "x"}))

    assert response.status_code == 202
    assert len(rec.calls) == 1


def test_enabled_without_secret_fails_startup(clean_env, fake):
    container = make_container(fake, keiki_enabled=True)

    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(RuntimeError, match="keiki signing secret missing"):
        asyncio.run(run())


def test_shutdown_cancels_a_running_task_quickly(clean_env, fake):
    rec = Recorder(block=True)
    started = time.monotonic()
    (response,), rec, app = serve(fake, [turn_request()], rec)

    assert response.status_code == 202
    assert rec.cancelled
    assert time.monotonic() - started < 1.5
    assert not app.state.keiki_tasks


def test_accept_error_still_answers_202(clean_env, fake):
    class Broken(Recorder):
        async def accept(self, turn, token):
            raise RuntimeError("boom")

    (response,), _, _ = serve(fake, [turn_request()], Broken())

    assert response.status_code == 202


def rejections(fake, request, **kw):
    with structlog.testing.capture_logs() as logs:
        response, _ = one(fake, request, **kw)
    return response, [e for e in logs if e["event"] == "keiki_turn"]


@pytest.fixture
def quiet_logging(clean_env):
    clean_env.setattr(
        "coolhunter_api.entrypoints.api.configure_logging", lambda _: None
    )


def test_failures_log_one_slug_line_each(quiet_logging, fake):
    raw = json.dumps(TURN).encode()
    cases = {
        "signature": turn_request(sig=False),
        "too-large": turn_request(b"x" * (256 * 1024 + 1), sig=False),
        "json": turn_request(b'{"turnId": "secret-text", '),
        "shape": turn_request(json.dumps({"turnId": ["secret-text"]}).encode()),
        "token": (
            "POST",
            "/keiki/turn",
            {"content": raw, "headers": {"Keiki-Signature": sign(raw)}},
        ),
    }
    for reason, request in cases.items():
        _, events = rejections(fake, request)
        assert len(events) == 1, reason
        event = events[0]
        assert {k: v for k, v in event.items() if k != "log_level"} == {
            "event": "keiki_turn",
            "outcome": "rejected",
            "reason": reason,
        }


def test_no_log_event_carries_the_turn_the_token_or_the_secret(quiet_logging, fake):
    with structlog.testing.capture_logs() as logs:
        one(fake, turn_request())
        one(fake, turn_request(sig=False))
    text = str(logs)
    for secret in (TOKEN, SECRET, "c1", "https://onkeiki.com/api/turns/t1"):
        assert secret not in text


# End to end: the real TurnProcessor, fake graph, Keiki over a mock transport.

TURN_URL = "https://onkeiki.com/api/turns/t1"
ATTACHMENT_URL = "https://onkeiki.com/files/a.png?sig=placeholder-sig"
E2E_TURN = {
    "turnId": "t1",
    "conversationId": "c1",
    "keiki": {"turnUrl": TURN_URL},
    "messages": [
        {
            "attachments": [
                {
                    "id": "a1",
                    "mimeType": "image/png",
                    "size": 100,
                    "url": ATTACHMENT_URL,
                }
            ]
        }
    ],
}


def serve_end_to_end(fake, bodies, conversation="c1"):
    """Post each body; returns (statuses, requests Keiki received)."""
    seen = []
    image = png()

    def keiki(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=image)
        return httpx.Response(200)

    container = make_container(
        fake,
        keiki_enabled=True,
        keiki_signing_secret=SECRET,
        keiki_conversation_id=conversation,
    )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(keiki)) as out:
            container.adapters.keiki_client.override(
                providers.Object(KeikiClient(out, ("onkeiki.com",)))
            )
            app = create_app(container)
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://t"
                ) as client:
                    statuses = []
                    for body in bodies:
                        headers = {
                            "Keiki-Turn-Token": TOKEN,
                            "Keiki-Signature": sign(body),
                        }
                        response = await client.post(
                            "/keiki/turn", content=body, headers=headers
                        )
                        statuses.append(response.status_code)
                    tasks = list(app.state.keiki_tasks)
                    if tasks:
                        await asyncio.wait_for(asyncio.gather(*tasks), 20)
                    return statuses

    return asyncio.run(run()), seen


def test_a_photo_turn_is_answered_end_to_end_once(quiet_logging, fake):
    body = json.dumps(E2E_TURN).encode()
    with structlog.testing.capture_logs() as logs:
        statuses, seen = serve_end_to_end(fake, [body, body])

    assert statuses == [202, 202]
    download = [r for r in seen if r.method == "GET"]
    posts = [r for r in seen if r.method == "POST"]
    assert len(download) == 1
    assert "authorization" not in download[0].headers
    messages = [r for r in posts if r.url.path.endswith("/messages")]
    completes = [r for r in posts if r.url.path.endswith("/complete")]
    texts = [json.loads(r.content)["text"] for r in messages]
    assert len(texts) == 2
    assert texts[0] == ACK
    assert "Person 1" in texts[1] or "Other" in texts[1]
    assert [json.loads(r.content) for r in completes] == [{"status": "completed"}]
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in posts)
    events = [(e["event"], e.get("outcome"), e.get("reason")) for e in logs]
    assert ("keiki_turn", "completed", None) in events
    assert ("keiki_turn", "ignored", "duplicate") in events
    for secret in (TOKEN, SECRET, "c1", TURN_URL, ATTACHMENT_URL):
        assert secret not in str(logs)


def test_another_conversation_is_ignored_end_to_end(quiet_logging, fake):
    body = json.dumps(E2E_TURN | {"conversationId": "someone-else"}).encode()
    with structlog.testing.capture_logs() as logs:
        statuses, seen = serve_end_to_end(fake, [body])

    assert statuses == [202]
    assert seen == []
    assert ("keiki_turn", "ignored", "conversation") in [
        (e["event"], e.get("outcome"), e.get("reason")) for e in logs
    ]
    assert "someone-else" not in str(logs) and "c1" not in str(logs)


def test_route_without_a_secret_fails_startup(clean_env, fake):
    # The route is registered from the first read of the settings; a later read that
    # lacks the secret must stop the boot rather than 500 on every request.
    enabled = Settings(_env_file=None, keiki_enabled=True, keiki_signing_secret=SECRET)
    bare = Settings(_env_file=None, keiki_enabled=False)
    reads = iter([enabled])
    container = make_container(fake)
    container.platform.settings.override(providers.Callable(lambda: next(reads, bare)))

    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(RuntimeError, match="keiki signing secret missing"):
        asyncio.run(run())
