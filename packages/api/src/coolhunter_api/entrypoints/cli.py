"""The `coolhunter-api` command line: serve the API, match a photo against it, or
check the Shopify catalog."""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import structlog

from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

_LOG = structlog.get_logger()
_DEFAULT_URL = "http://127.0.0.1:8000"


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout)


def _serve() -> int:
    import uvicorn  # only `serve` needs the server

    settings = Settings()
    configure_logging(settings.log_level, sys.stdout)
    if not settings.host.is_loopback:
        _LOG.warning("serving_on_non_loopback_host")
    uvicorn.run(
        "coolhunter_api.entrypoints.main:app",
        host=str(settings.host),
        port=settings.port,
    )
    return 0


_SLUG = re.compile(r"[a-z0-9-]{1,64}")
_MAX_PHOTO_BYTES = 10 * 1024 * 1024  # the server's default upload limit


class _Fail(Exception):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _slug(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return "invalid-response"
    slug = body.get("type") if isinstance(body, dict) else None
    if not isinstance(slug, str):
        return "http-error"
    slug = slug.rsplit("/", 1)[-1]
    return slug if _SLUG.fullmatch(slug) else "http-error"


def _summary(body: dict) -> str:
    lines = []
    for result in body["people"]:
        index = result["person"]["index"]
        for garment in result["garments"]:
            lines.append(_line(f"person {index}", garment))
    for garment in body["unassigned"]:
        lines.append(_line("unassigned", garment))
    return "\n".join(lines)


def _line(owner: str, garment: dict) -> str:
    count = len(garment["matches"])
    return f"{owner}: {garment['class']}: {garment['description']} -> {count} matches"


def _read_photo(path: str) -> bytes:
    try:
        with Path(path).open("rb") as handle:
            if os.fstat(handle.fileno()).st_size > _MAX_PHOTO_BYTES:
                raise _Fail("file too large", 2)
            data = handle.read(_MAX_PHOTO_BYTES + 1)
    except FileNotFoundError:
        raise _Fail("no such file", 2) from None
    except OSError:
        raise _Fail("cannot read file", 2) from None
    if len(data) > _MAX_PHOTO_BYTES:
        raise _Fail("file too large", 2)
    return data


def _base_url(raw: str) -> tuple[str, str]:
    """The URL to call and the same URL without credentials, safe to print."""
    try:
        parts = urlsplit(raw)
        _ = parts.port  # raises ValueError on a malformed port
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or any(c.isspace() or not c.isprintable() for c in raw)
        ):
            raise ValueError
        url = httpx.URL(raw)
        shown = str(url.copy_with(userinfo=b"")).rstrip("/")
    except httpx.InvalidURL, ValueError:
        raise _Fail("invalid url", 2) from None
    return str(url).rstrip("/"), shown


def _match(args: argparse.Namespace) -> int:
    raw = args.url or os.environ.get("COOLHUNTER_API_URL") or _DEFAULT_URL
    try:
        url, shown = _base_url(raw)
        data = _read_photo(args.photo)
        try:
            with _client(args.timeout) as client:
                response = client.post(
                    f"{url}/v1/match", files={"photo": ("photo", data)}
                )
        except httpx.InvalidURL:
            raise _Fail("invalid url", 2) from None
        except httpx.HTTPError:
            raise _Fail(f"cannot reach {shown}", 2) from None
        status = response.status_code
        if not 200 <= status < 300:
            raise _Fail(f"{_slug(response)} ({status})", 1)
        try:
            body = response.json()
            if not isinstance(body, dict):
                raise TypeError
            text = (
                _summary(body)
                if args.summary
                else json.dumps(body, indent=2 if args.pretty else None)
            )
        except ValueError, KeyError, TypeError, AttributeError:
            raise _Fail(f"invalid-response ({status})", 1) from None
    except _Fail as failure:
        print(f"error: {failure.message}", file=sys.stderr)
        return failure.code
    print(text)
    return 0


_SMOKE_QUERY = "white linen shirt"
_SMOKE_COUNTRY = "US"


async def _smoke_catalog_calls() -> list[str]:
    from coolhunter_api.domain.catalog import CatalogFilters, CatalogProduct, ProductRef
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer

    adapters = ShopperAdaptersContainer(settings=Settings())
    try:
        catalog = adapters.catalog()
        await catalog.check_tools()
        page = await catalog.search(
            _SMOKE_QUERY, CatalogFilters(country=_SMOKE_COUNTRY)
        )
        lines = ["tools ok", f"products {len(page.products)}"]
        refs = [ProductRef(product_id=p.id, variant_id=None) for p in page.products[:1]]
        found = await catalog.lookup(refs, _SMOKE_COUNTRY)
        hits = sum(isinstance(item, CatalogProduct) for item in found)
        lines.append(f"lookup {hits}")
        return lines
    finally:
        for close in adapters.closers():
            await close()


def _quiet_telemetry() -> None:
    """Configure Logfire to send and print nothing, so its spans make no noise."""
    import logfire

    logfire.configure(send_to_logfire=False, console=False)


def _smoke_catalog() -> int:
    """Call the live catalog once each way; print counts only, never product data."""
    from coolhunter_api.platform.errors import AppError

    _quiet_telemetry()
    try:
        lines = asyncio.run(_smoke_catalog_calls())
    except AppError as error:
        print(f"error: {error.slug}", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


_FRAGRANCE_PAUSE = 1.2  # the provider asks for paced usage
_FRAGRANCE_UNKNOWN = "Zzyzx Nonexistent Eau"


async def _smoke_fragrance_calls() -> list[str]:
    from coolhunter_api.domain.fragrance import FragranceRef
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
    from coolhunter_api.platform.errors import FragranceNotInIndex

    adapters = ShopperAdaptersContainer(settings=Settings())
    try:
        discovery = adapters.fragrance_discovery()
        called = ["recommend", "search"]
        recommended = await discovery.recommend(liked_notes=["vanilla"], limit=3)
        await asyncio.sleep(_FRAGRANCE_PAUSE)
        found = await discovery.search(query="citrus", limit=3)
        lines = [f"items {len(recommended.items)}", f"search items {len(found.items)}"]
        known = next((i.id for i in found.items + recommended.items), None)
        if known is not None:
            await asyncio.sleep(_FRAGRANCE_PAUSE)
            called.append("get")
            lookup = await discovery.get(FragranceRef(provider_id=known))
            lines.append(f"get {lookup.status}")
        await asyncio.sleep(_FRAGRANCE_PAUSE)
        called.append("get")
        try:
            unknown = (
                await discovery.get(FragranceRef(name=_FRAGRANCE_UNKNOWN))
            ).status
        except FragranceNotInIndex:
            unknown = "not-in-index"
        lines.append(f"unknown {unknown}")
        return [f"tools {' '.join(called)}", *lines]
    finally:
        for close in adapters.closers():
            await close()


def _smoke_fragrance() -> int:
    """Call the live fragrance MCP at most four times, paced; print counts and statuses only."""
    from coolhunter_api.platform.errors import AppError

    _quiet_telemetry()
    # httpx logs each request line at INFO; only the constant endpoint, but keep it quiet
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        lines = asyncio.run(_smoke_fragrance_calls())
    except AppError as error:
        print(f"error: {error.slug}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="coolhunter-api")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the API server")
    match = commands.add_parser("match", help="match a photo against a running API")
    match.add_argument("photo")
    match.add_argument("--url", help=f"API base URL (default {_DEFAULT_URL})")
    match.add_argument("--timeout", type=float, default=300)
    match.add_argument("--pretty", action="store_true", help="indent the JSON")
    match.add_argument("--summary", action="store_true", help="one line per garment")
    commands.add_parser(
        "smoke-catalog", help="check the Shopify catalog: tools, one search, one lookup"
    )
    commands.add_parser(
        "smoke-fragrance",
        help="check the 10ML fragrance MCP: recommend, search, two lookups (counts only)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "serve":
        return _serve()
    if args.command == "smoke-catalog":
        return _smoke_catalog()
    if args.command == "smoke-fragrance":
        return _smoke_fragrance()
    return _match(args)


if __name__ == "__main__":
    raise SystemExit(main())
