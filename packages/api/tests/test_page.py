import asyncio
import base64
import hashlib
import re
from importlib import resources

import httpx
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.entrypoints.api import create_app
from dependency_injector import providers


def call(method, path):
    """Drive the app without its lifespan: the page must need no adapter at all."""

    def boom():
        raise AssertionError("adapter resolved")

    container = ApplicationContainer()
    for name in ("finder", "describer", "shopping_search", "cache", "redis_client"):
        getattr(container.adapters, name).override(providers.Callable(boom))

    async def run():
        transport = httpx.ASGITransport(app=create_app(container))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.request(method, path)

    return asyncio.run(run())


def _source() -> str:
    return (
        resources.files("coolhunter_api.entrypoints")
        .joinpath("static/index.html")
        .read_text(encoding="utf-8")
    )


def _script(source: str) -> str:
    scripts = re.findall(r"<script>(.*?)</script>", source, re.DOTALL)
    assert len(scripts) == 1
    return scripts[0]


def test_page_is_served_with_security_headers():
    response = call("GET", "/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    digest = base64.b64encode(
        hashlib.sha256(_script(response.text).encode()).digest()
    ).decode()
    assert response.headers["content-security-policy"] == (
        "default-src 'none'; "
        f"script-src 'self' 'sha256-{digest}'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data: https:; connect-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    )


def test_page_source_has_no_injection_sinks_or_external_loads():
    source = _source()
    assert "http://" not in source
    assert "https://" not in source
    for sink in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert sink not in source
    assert not re.search(r"<script[^>]*\ssrc=", source)
    assert not re.search(r"<link[^>]*\shref=", source)
    assert "<iframe" not in source
    assert "<style" in source


def test_page_renders_response_strings_safely():
    script = _script(_source())
    assert "textContent" in script
    assert "new URL(" in script
    assert "=== 'https:'" in script
    assert "noopener noreferrer" in script
    assert "_blank" in script
    assert "no-referrer" in script
    assert "lazy" in script
    assert "revokeObjectURL" in script
    assert "naturalWidth" in script and "naturalHeight" in script
    assert "'/v1/match'" in script
    assert "photo" in script


def test_docs_endpoints_stay_closed_and_post_is_405():
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert call("GET", path).status_code == 404
    response = call("POST", "/")
    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


def test_page_resolves_no_adapter():
    # call() makes every adapter provider raise when resolved.
    assert call("GET", "/").status_code == 200
