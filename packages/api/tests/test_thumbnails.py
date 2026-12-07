"""HttpThumbnailFetcher: the guard, redirects, size cap, image check and retries, on httpx.MockTransport."""

import asyncio
import warnings
from io import BytesIO

import httpx
import pytest
from coolhunter_api.infrastructure import thumbnails as module
from coolhunter_api.infrastructure.thumbnails import HttpThumbnailFetcher
from coolhunter_api.platform.errors import ThumbnailRejected
from PIL import Image

HOSTS = ("Images.Example.com", "cdn.example.com")
URL = "https://images.example.com/a.png"


def png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "red").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def pause(seconds):
        pass

    monkeypatch.setattr(module, "_pause", pause)


def run(handler, url=URL, max_bytes=10_000):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            fetcher = HttpThumbnailFetcher(client, HOSTS, max_bytes, timeout=5.0)
            return await fetcher.fetch(url)

    return asyncio.run(go())


def ok(request):
    return httpx.Response(200, content=png(), headers={"content-type": "text/plain"})


def rejected(handler, url=URL, max_bytes=10_000):
    with pytest.raises(ThumbnailRejected) as info:
        run(handler, url, max_bytes)
    return info.value


def test_fetches_an_allowed_host():
    assert run(ok) == png()


def test_http_scheme_rejected():
    calls = []
    rejected(lambda r: calls.append(r) or ok(r), "http://images.example.com/a.png")
    assert calls == []


def test_uppercase_https_scheme_allowed():
    assert run(ok, "HTTPS://IMAGES.example.com/a.png") == png()


def test_unlisted_host_rejected():
    rejected(ok, "https://evil.example.org/a.png")


def test_userinfo_rejected():
    rejected(ok, "https://user:pw@images.example.com/a.png")


def test_odd_port_rejected():
    rejected(ok, "https://images.example.com:8443/a.png")


def test_explicit_443_allowed():
    assert run(ok, "https://images.example.com:443/a.png") == png()


def test_redirect_to_allowed_host_followed():
    def handler(request):
        if request.url.host == "images.example.com":
            return httpx.Response(
                302, headers={"location": "https://cdn.example.com/b.png"}
            )
        return ok(request)

    assert run(handler) == png()


def test_relative_redirect_followed():
    def handler(request):
        if request.url.path == "/a.png":
            return httpx.Response(301, headers={"location": "/b.png"})
        return ok(request)

    assert run(handler) == png()


def test_redirect_off_host_rejected():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(
            302, headers={"location": "https://evil.example.org/b.png"}
        )

    rejected(handler)
    assert calls == ["images.example.com"]


def test_redirect_to_http_rejected():
    rejected(
        lambda r: httpx.Response(302, headers={"location": "http://cdn.example.com/b"})
    )


def test_redirect_without_location_rejected():
    rejected(lambda r: httpx.Response(302))


def test_too_many_redirects_rejected():
    rejected(lambda r: httpx.Response(302, headers={"location": "/next"}))


def test_two_redirects_allowed():
    def handler(request):
        step = {"/a.png": "/b", "/b": "/c"}.get(request.url.path)
        if step:
            return httpx.Response(302, headers={"location": step})
        return ok(request)

    assert run(handler) == png()


def test_oversize_body_aborted():
    rejected(lambda r: httpx.Response(200, content=png() + b"0" * 5000), max_bytes=100)


def test_oversize_content_length_rejected_early():
    rejected(
        lambda r: httpx.Response(
            200, content=png(), headers={"content-length": "999999"}
        ),
        max_bytes=100,
    )


def test_non_image_body_rejected():
    rejected(
        lambda r: httpx.Response(
            200, content=b"<html>nope</html>", headers={"content-type": "image/png"}
        )
    )


def test_transient_5xx_retries_then_succeeds():
    responses = [httpx.Response(503), httpx.Response(429), ok(None)]
    assert run(lambda r: responses.pop(0)) == png()


def test_transport_error_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("boom")
        return ok(request)

    assert run(handler) == png()


def test_persistent_5xx_gives_up_after_three_attempts():
    calls = []
    rejected(lambda r: calls.append(1) or httpx.Response(500))
    assert len(calls) == 3


@pytest.mark.parametrize("status", [403, 404])
def test_4xx_is_rejected_without_retry(status):
    calls = []
    rejected(lambda r: calls.append(1) or httpx.Response(status))
    assert len(calls) == 1


def test_rejection_message_is_empty():
    error = rejected(
        lambda r: httpx.Response(404), "https://user:secret@images.example.com/x"
    )
    assert str(error) == ""
    assert error.__cause__ is None
    assert error.__suppress_context__


def test_client_does_not_follow_redirects_itself():
    # The injected client may follow redirects by default; the fetcher must still check every hop.
    async def go():
        def handler(request):
            if request.url.host == "images.example.com":
                return httpx.Response(
                    302, headers={"location": "https://evil.example.org/b"}
                )
            return ok(request)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), follow_redirects=True
        ) as client:
            return await HttpThumbnailFetcher(client, HOSTS, 10_000, 5.0).fetch(URL)

    with pytest.raises(ThumbnailRejected):
        asyncio.run(go())


def test_retry_emits_no_deprecation_warning():
    responses = [httpx.Response(429), ok(None)]
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert run(lambda r: responses.pop(0)) == png()
