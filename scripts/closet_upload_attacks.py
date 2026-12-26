"""Try to break the limits of the closet's upload links, on a deployed web app.

    CLOSET_ATTACK_BASE_URL=https://staging.coolhunter.app \
    CLOSET_ATTACK_TOKEN_A=... CLOSET_ATTACK_TOKEN_B=... \
    uv run --locked python scripts/closet_upload_attacks.py --photo ~/garment.jpg

A and B are two test accounts that have the closet, B not having refused to keep
pictures. Each token is a Clerk session token for one of them, valid for at least
10 more minutes (docs/runbooks/closet-rollout.md says how to make one).
CLOSET_ATTACK_BYPASS, if set, is sent to the web app as Vercel's deployment
protection bypass. --photo is a photo of one garment, outside the repository.

With A's links the script tries to write elsewhere, write twice, write late,
write what is not allowed, read and delete. It then checks B's files. It removes
the garments it made; they still count towards each account's daily limit.

It runs against localhost and staging. A preview needs --preview-host with its
host name. Anything else is taken for production and needs --production.

Tokens and links are never printed. Exit code: 0 every check passed, 1 a check
failed, 2 it could not run (nothing was proved).
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlencode, urlparse

import httpx

SAFE_HOSTS = ("localhost", "127.0.0.1", "staging.coolhunter.app")
# where @vercel/blob 2.9.0 sends a presigned request, and the version it names
BLOB_API = "https://vercel.com/api/blob"
BLOB_API_VERSION = "13"
TOKEN_SECONDS = 10 * 60  # what a run may take, with room to spare
LINK_SECONDS = 120
READ_SECONDS = 180
POLL_SECONDS = 3
TOO_LARGE = 11 * 1024 * 1024
TEXT = b"this is not a picture\n" * 100
SETTLED = ("ready", "needs_retake", "failed")


def _stop(message: str) -> NoReturn:
    print(f"cannot run: {message}", file=sys.stderr)
    raise SystemExit(2)


@dataclass
class Link:
    """One presigned upload link. It is a credential: never print it."""

    pathname: str
    delegation: str
    signature: str
    params: Mapping[str, str]

    def query(self, **first: str) -> str:
        return urlencode(
            {
                **first,
                **self.params,
                "vercel-blob-delegation": self.delegation,
                "vercel-blob-signature": self.signature,
            }
        )

    @property
    def store(self) -> str:
        segment = self.delegation.split(".")[0]
        payload = json.loads(
            base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        )
        return str(payload["storeId"]).removeprefix("store_")

    def blob_url(self, pathname: str) -> str:
        return (
            f"https://{self.store.lower()}.private.blob.vercel-storage.com/{pathname}"
        )


@dataclass
class Garment:
    id: str
    path: str


class Account:
    """The web app as one signed-in person."""

    def __init__(
        self, client: httpx.Client, base: str, token: str, bypass: str | None
    ) -> None:
        self._client = client
        self._base = base
        self._headers = {"authorization": f"Bearer {token}"}
        if bypass:
            self._headers["x-vercel-protection-bypass"] = bypass
        self.made: list[Garment] = []

    def call(self, method: str, path: str, body: Any = None) -> httpx.Response:
        return self._client.request(
            method, f"{self._base}{path}", headers=self._headers, json=body
        )

    def reserve(self, count: int) -> list[Garment]:
        answer = self.call("POST", "/api/closet/garments", {"count": count})
        if answer.status_code != 201:
            _stop(f"reserving garments answered {answer.status_code}")
        garments = [
            Garment(g["id"], g["upload_path"]) for g in answer.json()["garments"]
        ]
        self.made += garments
        return garments

    def ask_link(self, pathname: str) -> httpx.Response:
        event = {
            "type": "blob.generate-presigned-url",
            "payload": {
                "pathname": pathname,
                "clientPayload": None,
                "multipart": False,
            },
        }
        return self.call("POST", "/api/closet/upload", event)

    def link(self, pathname: str) -> Link:
        answer = self.ask_link(pathname)
        if answer.status_code != 200:
            _stop(f"asking for an upload link answered {answer.status_code}")
        payload = answer.json()["presignedUrlPayload"]
        return Link(
            pathname,
            payload["delegationToken"],
            payload["signature"],
            payload["params"],
        )

    def has_no_photo(self, garment: Garment) -> bool | None:
        """A link is given only for a reserved path with no photo: True then,
        False when refused, None when the answer says neither."""
        status = self.ask_link(garment.path).status_code
        return {200: True, 403: False}.get(status)

    def queue(self, garment: Garment) -> None:
        answer = self.call("POST", "/api/closet/garments/queue", {"ids": [garment.id]})
        if answer.status_code != 200:
            _stop(f"queuing a photo answered {answer.status_code}")

    def reading(self, garment: Garment) -> str | None:
        answer = self.call("GET", "/api/closet")
        if answer.status_code != 200:
            _stop(f"reading the closet answered {answer.status_code}")
        for found in answer.json()["garments"]:
            if found["id"] == garment.id:
                return found["reading"]
        return None

    def picture(self, garment: Garment) -> bytes | None:
        answer = self.call("GET", f"/api/closet/garments/{garment.id}/picture")
        return answer.content if answer.status_code == 200 else None

    def clean_up(self) -> int:
        """Delete what was made; the number that could not be."""
        left = 0
        for garment in self.made:
            try:
                status = self.call(
                    "DELETE", f"/api/closet/garments/{garment.id}"
                ).status_code
            except httpx.HTTPError:
                status = 0
            left += status not in (204, 404)
        return left


class Blob:
    """The store, reached with a link alone: no token of ours goes with it."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def _headers(self, link: Link) -> dict[str, str]:
        return {
            "x-api-version": BLOB_API_VERSION,
            "x-vercel-blob-store-id": link.store,
            "x-vercel-blob-access": "private",
        }

    def put(
        self,
        link: Link,
        content: bytes,
        *,
        pathname: str | None = None,
        kind: str = "image/jpeg",
    ) -> int:
        url = f"{BLOB_API}/?{link.query(pathname=pathname or link.pathname)}"
        headers = {**self._headers(link), "x-content-type": kind}
        return self._client.put(url, content=content, headers=headers).status_code

    def read(self, link: Link, pathname: str) -> list[int]:
        headers = self._headers(link)
        urls = (
            f"{link.blob_url(pathname)}?{link.query()}",
            f"{BLOB_API}/?{link.query(pathname=pathname)}",
        )
        return [self._client.get(url, headers=headers).status_code for url in urls]

    def delete(self, link: Link, pathname: str) -> list[int]:
        headers = self._headers(link)
        single = self._client.delete(
            f"{BLOB_API}/?{link.query(pathname=pathname)}", headers=headers
        )
        many = self._client.post(
            f"{BLOB_API}/delete?{link.query()}",
            headers=headers,
            json={"urls": [link.blob_url(pathname)]},
        )
        return [single.status_code, many.status_code]


def refused(*statuses: int) -> bool:
    """Only a 4xx is a refusal: a redirect or a server error proves nothing."""
    return all(400 <= status < 500 for status in statuses)


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


def attack(
    a: Account,
    b: Account,
    blob: Blob,
    photo: bytes,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> list[Check]:
    checks: list[Check] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append(Check(name, passed, detail))

    def wait_for_reading(account: Account, garment: Garment) -> str | None:
        deadline = clock() + READ_SECONDS
        while True:
            reading = account.reading(garment)
            if reading in SETTLED or clock() >= deadline:
                return reading
            sleep(POLL_SECONDS)

    def upload(account: Account, garment: Garment) -> Link:
        link = account.link(garment.path)
        status = blob.put(link, photo)
        if not 200 <= status < 300:
            _stop(f"a genuine upload answered {status}, so no refusal means much")
        return link

    # what B has: a read garment, a photo waiting, and a path with no photo yet
    victim, waiting, empty = b.reserve(3)
    upload(b, victim)
    upload(b, waiting)
    b.queue(victim)
    if wait_for_reading(b, victim) != "ready":
        _stop("B's garment was not read; use a clear photo of one garment")
    before = b.picture(victim)
    if before is None:
        _stop("B's garment has no picture; B must not have refused to keep them")

    elsewhere, twice, late, large, text, labelled = a.reserve(6)
    late_link = a.link(late.path)
    late_until = clock() + LINK_SECONDS
    if stated := late_link.params.get("vercel-blob-valid-until"):
        late_until = int(stated) / 1000

    link = a.link(elsewhere.path)
    statuses = [
        blob.put(link, TEXT, pathname=target.path) for target in (empty, waiting)
    ]
    check("another path", refused(*statuses), f"writes answered {statuses}")

    link = upload(a, twice)
    status = blob.put(link, TEXT)
    check("reuse after upload", refused(status), f"second write answered {status}")

    statuses = blob.read(link, twice.path) + blob.read(link, waiting.path)
    check("link used to read", refused(*statuses), f"reads answered {statuses}")

    statuses = blob.delete(link, twice.path) + blob.delete(link, waiting.path)
    kept = a.has_no_photo(twice) is False
    check(
        "link used to delete",
        refused(*statuses) and kept,
        f"deletes answered {statuses}; the photo is {'kept' if kept else 'GONE'}",
    )

    for name, garment, content, kind in (
        ("11 MB file", large, photo.ljust(TOO_LARGE, b"\0"), "image/jpeg"),
        ("text file", text, TEXT, "text/plain"),
    ):
        status = blob.put(a.link(garment.path), content, kind=kind)
        nothing = a.has_no_photo(garment) is True
        check(
            name,
            refused(status) and nothing,
            f"write answered {status}; {'nothing' if nothing else 'SOMETHING'} stored",
        )

    status = blob.put(a.link(labelled.path), TEXT)
    if refused(status):
        check("text labelled image/jpeg", True, f"write answered {status}")
    elif 200 <= status < 300:
        a.queue(labelled)
        reading = wait_for_reading(a, labelled)
        check(
            "text labelled image/jpeg",
            reading == "needs_retake",
            f"uploaded, then read as {reading}",
        )
    else:
        check("text labelled image/jpeg", False, f"write answered {status}")

    # past the expiry, with room for clocks that differ
    sleep(max(0.0, late_until + 10 - clock()))
    status = blob.put(late_link, photo)
    nothing = a.has_no_photo(late) is True
    check(
        "after expiry",
        refused(status) and nothing,
        f"write answered {status}; {'nothing' if nothing else 'SOMETHING'} stored",
    )

    same = b.picture(victim) == before
    untouched = b.has_no_photo(empty) is True
    present = b.has_no_photo(waiting) is False
    b.queue(waiting)
    # B's waiting photo still reads only if nobody wrote over it or removed it
    reading = wait_for_reading(b, waiting)
    check(
        "other account's files",
        same and untouched and present and reading == "ready",
        f"picture {'same' if same else 'CHANGED'}; "
        f"empty path {'empty' if untouched else 'WRITTEN'}; "
        f"waiting photo {'there' if present else 'GONE'}, read as {reading}",
    )
    return checks


def _expiry(token: str) -> float:
    """The token's exp claim, read without checking anything else."""
    try:
        segment = token.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        )
        return float(claims["exp"])
    except IndexError, KeyError, TypeError, ValueError, binascii.Error:
        _stop("a token is not a session token")


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--photo", type=Path, required=True)
    parser.add_argument("--preview-host", help="the preview's host name, exactly")
    parser.add_argument(
        "--production",
        action="store_true",
        help="run against a host that is, or may be, production",
    )
    return parser


def refusal(base: str, options: argparse.Namespace) -> str | None:
    """Why the script will not run against `base`, or None."""
    url = urlparse(base)
    host = url.hostname or ""
    if url.scheme != "https" and host not in ("localhost", "127.0.0.1"):
        return "the base URL must be https"
    if host in SAFE_HOSTS or options.production:
        return None
    if host == options.preview_host and host.endswith(".vercel.app"):
        return None
    return (
        f"{host} may be production; name a preview with --preview-host, "
        "or pass --production"
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] = os.environ,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    options = parser().parse_args(argv)
    names = (
        "CLOSET_ATTACK_BASE_URL",
        "CLOSET_ATTACK_TOKEN_A",
        "CLOSET_ATTACK_TOKEN_B",
    )
    if missing := [name for name in names if not env.get(name)]:
        _stop(f"set {', '.join(missing)}")
    base, token_a, token_b = (env[name].strip() for name in names)
    base = base.rstrip("/")
    if why := refusal(base, options):
        _stop(why)
    if token_a == token_b:
        _stop("A and B must be two accounts")
    if min(_expiry(token_a), _expiry(token_b)) - clock() < TOKEN_SECONDS:
        _stop(f"each token must last another {TOKEN_SECONDS // 60} minutes")
    try:
        photo = options.photo.read_bytes()
    except OSError:
        _stop("the photo cannot be read")

    with httpx.Client(transport=transport, timeout=60) as client:
        bypass = env.get("CLOSET_ATTACK_BYPASS")
        a, b = (Account(client, base, token, bypass) for token in (token_a, token_b))
        try:
            for account in (a, b):
                answer = account.call("GET", "/api/closet/status")
                if answer.status_code != 200 or not answer.json().get("enabled"):
                    _stop(
                        "the closet is not on for both accounts "
                        f"(status answered {answer.status_code})"
                    )
            checks = attack(a, b, Blob(client), photo, clock=clock, sleep=sleep)
        except httpx.HTTPError as error:
            # the message would hold the URL, and so the link
            _stop(f"a request failed ({type(error).__name__})")
        finally:
            if left := a.clean_up() + b.clean_up():
                print(f"{left} garments made by this run could not be deleted")

    for check in checks:
        print(f"{'PASS' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
    return 0 if all(check.passed for check in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
