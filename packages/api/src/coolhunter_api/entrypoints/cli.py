"""The `coolhunter-api` command line: serve the API, or match a photo against it."""

import argparse
import json
import logging
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from coolhunter_api.platform.settings import Settings

_LOG = logging.getLogger(__name__)
_DEFAULT_URL = "http://127.0.0.1:8000"


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout)


def _serve() -> int:
    import uvicorn  # only `serve` needs the server

    settings = Settings()
    if not settings.host.is_loopback:
        _LOG.warning("serving on non-loopback host %s", settings.host)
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "serve":
        return _serve()
    return _match(args)


if __name__ == "__main__":
    raise SystemExit(main())
