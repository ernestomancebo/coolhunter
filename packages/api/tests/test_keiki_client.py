"""KeikiClient: host guard, capped download, bearer handling and retries, on httpx.MockTransport."""

import asyncio
import json

import httpx
import pytest
from coolhunter_api.infrastructure import keiki as module
from coolhunter_api.infrastructure.keiki import KeikiClient, KeikiError

HOSTS = ("onkeiki.com",)
TURN = "https://onkeiki.com/api/turns/t1"
ATTACHMENT = "https://onkeiki.com/files/a.png?sig=placeholder-sig"
TOKEN = "placeholder-token"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def pause(seconds):
        pass

    monkeypatch.setattr(module, "_pause", pause)


def run(handler, call):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await call(KeikiClient(client, HOSTS))

    return asyncio.run(go())


@pytest.mark.parametrize(
    "url",
    [
        "http://onkeiki.com/a",
        "https://onkeiki.com.evil.test/a",
        "https://evil.test/a",
        "https://203.0.113.7/a",
        "https://onkeiki.com@evil.test/",
        "https://sub.onkeiki.com/a",
        "https://onkeiki.com:8443/a",
        "not a url",
    ],
)
def test_check_url_refuses(url):
    assert KeikiClient(httpx.AsyncClient(), HOSTS).check_url(url) is False


def test_check_url_allows_listed_host():
    client = KeikiClient(httpx.AsyncClient(), HOSTS)
    assert client.check_url(ATTACHMENT) is True


@pytest.mark.parametrize("url", ["http://onkeiki.com/a", "https://evil.test/a"])
def test_refused_urls_make_no_request(url):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, content=b"x")

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.download(url, 100))
    with pytest.raises(KeikiError):
        run(handler, lambda c: c.send_message(url, TOKEN, "hi", "k"))
    with pytest.raises(KeikiError):
        run(handler, lambda c: c.complete(url, TOKEN, "failed"))
    assert calls == []


def test_download_returns_bytes_without_bearer():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=b"abc")

    assert run(handler, lambda c: c.download(ATTACHMENT, 10)) == b"abc"
    assert "authorization" not in seen[0].headers


def test_download_over_cap_stops_early():
    read = []

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(1000):
                read.append(1)
                yield b"x" * 1000

    def handler(request):
        return httpx.Response(200, stream=Stream())

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.download(ATTACHMENT, 1500))
    assert len(read) < 10


def test_download_content_length_over_cap_refused():
    def handler(request):
        return httpx.Response(200, content=b"x" * 50, headers={"content-length": "50"})

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.download(ATTACHMENT, 10))


def test_redirect_is_refused_without_a_second_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "https://evil.test/x"})

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.download(ATTACHMENT, 100))
    assert len(calls) == 1


def test_non_200_download_raises():
    with pytest.raises(KeikiError):
        run(lambda r: httpx.Response(404), lambda c: c.download(ATTACHMENT, 100))


def test_send_message_posts_json_with_bearer():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    run(handler, lambda c: c.send_message(TURN, TOKEN, "hello", "key-1"))
    request = seen[0]
    assert str(request.url) == f"{TURN}/messages"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {"text": "hello", "idempotencyKey": "key-1"}


def test_complete_body_with_and_without_error():
    bodies = []

    def handler(request):
        assert str(request.url) == f"{TURN}/complete"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        bodies.append(json.loads(request.content))
        return httpx.Response(200)

    run(handler, lambda c: c.complete(TURN, TOKEN, "completed"))
    run(handler, lambda c: c.complete(TURN, TOKEN, "failed", "boom"))
    assert bodies == [{"status": "completed"}, {"status": "failed", "error": "boom"}]


def test_two_503_then_200_succeeds():
    codes = iter([503, 503, 200])
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(next(codes))

    run(handler, lambda c: c.send_message(TURN, TOKEN, "hi", "k"))
    assert len(calls) == 3


def test_three_503_raises():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503)

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.complete(TURN, TOKEN, "failed"))
    assert len(calls) == 3


def test_connect_errors_are_retried():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.send_message(TURN, TOKEN, "hi", "k"))
    assert len(calls) == 3


def test_client_error_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, text=f"bad {TOKEN}")

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.send_message(TURN, TOKEN, "hi", "k"))
    assert len(calls) == 1


def test_errors_never_carry_the_token_or_url():
    def handler(request):
        raise httpx.ConnectError(f"{request.url} {TOKEN}", request=request)

    with pytest.raises(KeikiError) as info:
        run(handler, lambda c: c.send_message(TURN, TOKEN, "hi", "k"))
    text = repr(info.value) + str(info.value)
    assert TOKEN not in text and "onkeiki" not in text
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_download_asks_for_identity_encoding():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=b"abc")

    run(handler, lambda c: c.download(ATTACHMENT, 10))
    assert seen[0].headers["accept-encoding"] == "identity"


@pytest.mark.parametrize("encoding", ["gzip", "br", "deflate"])
def test_encoded_download_is_refused(encoding):
    def handler(request):
        return httpx.Response(
            200, content=b"abc", headers={"content-encoding": encoding}
        )

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.download(ATTACHMENT, 10))


def test_identity_encoded_download_is_accepted():
    def handler(request):
        return httpx.Response(
            200, content=b"abc", headers={"content-encoding": "identity"}
        )

    assert run(handler, lambda c: c.download(ATTACHMENT, 10)) == b"abc"


@pytest.mark.parametrize(
    "error",
    [httpx.ReadError("x"), httpx.RemoteProtocolError("x"), httpx.WriteError("x")],
)
def test_read_and_protocol_errors_are_not_retried(error):
    calls = []

    def handler(request):
        calls.append(request)
        raise error

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.complete(TURN, TOKEN, "completed"))
    with pytest.raises(KeikiError):
        run(handler, lambda c: c.send_message(TURN, TOKEN, "hi", "k"))
    assert len(calls) == 2


def test_timeouts_are_retried():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("x", request=request)

    with pytest.raises(KeikiError):
        run(handler, lambda c: c.complete(TURN, TOKEN, "completed"))
    assert len(calls) == 3
