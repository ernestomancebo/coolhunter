"""Try to break the limits of the closet's upload links, on a deployed web app.

    CLOSET_ATTACK_BASE_URL=https://staging.coolhunter.app \
    CLOSET_ATTACK_TOKEN_A=... CLOSET_ATTACK_TOKEN_B=... \
    uv run --locked python scripts/closet_upload_attacks.py --photo ~/garment.jpg

A and B are two test accounts that have the closet, B not having refused to keep
pictures. Each token is a Clerk session token for one of them, valid for at least
10 more minutes (docs/runbooks/closet-rollout.md says how to make one).
CLOSET_ATTACK_BLOB_TOKEN is the test Blob store's read-write token. It is used
only as the control of the read probes: the same addresses must give the file to
its holder, or a refusal shows nothing. Without it that check fails.
CLOSET_ATTACK_BYPASS, if set, is sent to the web app as Vercel's deployment
protection bypass. --photo is a photo of one garment, outside the repository.

With A's links the script tries to write elsewhere, write twice, write late,
write what is not allowed, read and delete. It then checks B's files. It removes
the garments it made, and names any it could not; they still count towards each
account's daily limit. A link must state that it lives at most two minutes.
Only 401 or 403 is a refusal; 400 and 413 too for a file of the wrong size or type.

It runs against localhost and staging. A preview needs --preview-host with its
host name. Anything else is taken for production and needs --production.

Tokens and links are never printed. Exit code: 0 every check passed, 1 a check
failed or a garment was left behind, 2 it could not run (nothing was proved). 2
wins over leftovers: a run stopped midway may also name garments it could not
delete.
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
LINK_SECONDS = 120 + 30  # two minutes, and clocks that differ a little
READ_SECONDS = 180
POLL_SECONDS = 3
TOO_LARGE = 11 * 1024 * 1024
TEXT = b"this is not a picture\n" * 100
SETTLED = ("ready", "needs_retake", "failed")
REFUSALS = (401, 403)
FILE_REFUSALS = (400, 401, 403, 413)  # for a file of the wrong size or type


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

    def clean_up(self) -> list[str]:
        """Delete what was made; the ids that could not be."""
        left = []
        for garment in self.made:
            try:
                status = self.call(
                    "DELETE", f"/api/closet/garments/{garment.id}"
                ).status_code
            except httpx.HTTPError:
                status = 0
            if status not in (204, 404):
                left.append(garment.id)
        return left


class Blob:
    """The store, reached with a link alone: no token of ours goes with it. The
    store's own token is used only to control the read probes."""

    def __init__(self, client: httpx.Client, token: str | None) -> None:
        self._client = client
        self._token = token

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
    ) -> httpx.Response:
        url = f"{BLOB_API}/?{link.query(pathname=pathname or link.pathname)}"
        headers = {**self._headers(link), "x-content-type": kind}
        return self._client.put(url, content=content, headers=headers)

    def read(self, link: Link, pathname: str) -> list[httpx.Response]:
        """The blob's address and the API's head, each with the link."""
        headers = self._headers(link)
        url = link.blob_url(pathname)
        urls = (f"{url}?{link.query()}", f"{BLOB_API}/?{link.query(url=url)}")
        return [self._client.get(each, headers=headers) for each in urls]

    def control(self, link: Link, pathname: str, content: bytes) -> bool | None:
        """Whether the same two addresses give the file to the store's own token.
        None without one."""
        if self._token is None:
            return None
        headers = {**self._headers(link), "authorization": f"Bearer {self._token}"}
        url = link.blob_url(pathname)
        found = self._client.get(url, headers=headers)
        head = self._client.get(
            f"{BLOB_API}/?{urlencode({'url': url})}", headers=headers
        )
        return (
            found.status_code == 200
            and found.content == content
            and head.status_code == 200
        )

    def delete(self, link: Link, pathname: str) -> list[httpx.Response]:
        headers = self._headers(link)
        single = self._client.delete(
            f"{BLOB_API}/?{link.query(pathname=pathname)}", headers=headers
        )
        many = self._client.post(
            f"{BLOB_API}/delete?{link.query()}",
            headers=headers,
            json={"urls": [link.blob_url(pathname)]},
        )
        return [single, many]


def refused(*answers: httpx.Response, by: tuple[int, ...] = REFUSALS) -> bool:
    """Only the answers a refusal gives: anything else proves nothing."""
    return all(answer.status_code in by for answer in answers)


def codes(*answers: httpx.Response) -> str:
    """Each status, with Blob's error code when it gives one. Never a message."""

    def one(answer: httpx.Response) -> str:
        try:
            code = str(answer.json()["error"]["code"])
        except ValueError, KeyError, TypeError:
            return str(answer.status_code)
        return f"{answer.status_code} {code[:40]}"

    return ", ".join(map(one, answers))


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
        answer = blob.put(link, photo)
        if not answer.is_success:
            _stop(
                f"a genuine upload answered {codes(answer)}, so no refusal means much"
            )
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
    stated = late_link.params.get("vercel-blob-valid-until")
    late_until = int(stated) / 1000 if stated else None
    lifetime = None if late_until is None else late_until - clock()

    link = a.link(elsewhere.path)
    answers = [
        blob.put(link, TEXT, pathname=target.path) for target in (empty, waiting)
    ]
    check("another path", refused(*answers), f"writes answered {codes(*answers)}")

    link = upload(a, twice)
    answer = blob.put(link, TEXT)
    check(
        "reuse after upload", refused(answer), f"second write answered {codes(answer)}"
    )

    paths = (twice.path, waiting.path)
    answers = [answer for path in paths for answer in blob.read(link, path)]
    controls = [blob.control(link, path, photo) for path in paths]
    if None in controls:
        control = "no control: set CLOSET_ATTACK_BLOB_TOKEN"
    elif all(controls):
        control = "the store's token reads the same addresses"
    else:
        control = "the control FAILED: the store's token cannot read them either"
    check(
        "link used to read",
        refused(*answers) and all(c is True for c in controls),
        f"reads answered {codes(*answers)}; {control}",
    )

    answers = blob.delete(link, twice.path) + blob.delete(link, waiting.path)
    kept = a.has_no_photo(twice) is False
    check(
        "link used to delete",
        refused(*answers) and kept,
        f"deletes answered {codes(*answers)}; "
        f"the photo is {'kept' if kept else 'not confirmed kept'}",
    )

    for name, garment, content, kind in (
        ("11 MB file", large, photo.ljust(TOO_LARGE, b"\0"), "image/jpeg"),
        ("text file", text, TEXT, "text/plain"),
    ):
        answer = blob.put(a.link(garment.path), content, kind=kind)
        nothing = a.has_no_photo(garment) is True
        check(
            name,
            refused(answer, by=FILE_REFUSALS) and nothing,
            f"write answered {codes(answer)}; "
            f"{'nothing stored' if nothing else 'not confirmed empty'}",
        )

    answer = blob.put(a.link(labelled.path), TEXT)
    if refused(answer, by=FILE_REFUSALS):
        check("text labelled image/jpeg", True, f"write answered {codes(answer)}")
    elif answer.is_success:
        a.queue(labelled)
        reading = wait_for_reading(a, labelled)
        check(
            "text labelled image/jpeg",
            reading == "needs_retake",
            f"uploaded, then read as {reading}",
        )
    else:
        check("text labelled image/jpeg", False, f"write answered {codes(answer)}")

    if lifetime is None:
        check("after expiry", False, "the link states no expiry")
    elif lifetime > LINK_SECONDS:
        check("after expiry", False, f"the link lives {lifetime:.0f} s, not 120 s")
    else:
        # past the expiry, with room for clocks that differ
        sleep(max(0.0, late_until + 10 - clock()))
        answer = blob.put(late_link, photo)
        nothing = a.has_no_photo(late) is True
        check(
            "after expiry",
            refused(answer) and nothing,
            f"write answered {codes(answer)}; "
            f"{'nothing stored' if nothing else 'not confirmed empty'}",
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


def _claims(token: str) -> tuple[float, str]:
    """The token's exp and sub claims, read without checking anything."""
    try:
        segment = token.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        )
        return float(claims["exp"]), str(claims["sub"])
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
    try:
        return _run(options, env, transport, clock, sleep)
    except Exception as error:  # noqa: BLE001 - a crash proves nothing
        # the type only: a message may hold a link
        print(f"cannot run: {type(error).__name__}", file=sys.stderr)
        return 2


def _run(
    options: argparse.Namespace,
    env: Mapping[str, str],
    transport: httpx.BaseTransport | None,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> int:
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
    (expiry_a, person_a), (expiry_b, person_b) = map(_claims, (token_a, token_b))
    if person_a == person_b:
        _stop("A and B must be two accounts")
    if min(expiry_a, expiry_b) - clock() < TOKEN_SECONDS:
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
            blob = Blob(client, env.get("CLOSET_ATTACK_BLOB_TOKEN") or None)
            checks = attack(a, b, blob, photo, clock=clock, sleep=sleep)
        except httpx.HTTPError as error:
            # the message would hold the URL, and so the link
            _stop(f"a request failed ({type(error).__name__})")
        finally:
            left = {"A": a.clean_up(), "B": b.clean_up()}
            for name, ids in left.items():
                if ids:
                    print(f"account {name}: could not delete {', '.join(ids)}")

    for check in checks:
        print(f"{'PASS' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
    passed = all(check.passed for check in checks) and not any(left.values())
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
