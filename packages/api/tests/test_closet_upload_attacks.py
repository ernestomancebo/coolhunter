"""scripts/closet_upload_attacks.py against a fake web app and Blob store.

The fake enforces what a link allows; each test switches one rule off and expects
the script to notice.
"""

import base64
import importlib.util
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]


def _load():
    spec = importlib.util.spec_from_file_location(
        "closet_upload_attacks", ROOT / "scripts" / "closet_upload_attacks.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


at = _load()

BASE = "https://staging.coolhunter.app"
PHOTO = b"\xff\xd8\xff photo of a garment"
NOW = 1_800_000_000.0


def jwt(expires: float, sub: str = "user_a") -> str:
    claims = {"exp": expires, "sub": sub}
    part = base64.urlsafe_b64encode(json.dumps(claims).encode())
    return f"h.{part.decode().rstrip('=')}.s"


TOKEN_A = jwt(NOW + 1800)
TOKEN_B = jwt(NOW + 1801, "user_b")
BLOB_TOKEN = "vercel_blob_rw_abc_secret"
OWNERS = {f"Bearer {TOKEN_A}": "a", f"Bearer {TOKEN_B}": "b"}
ENV = {
    "CLOSET_ATTACK_BASE_URL": BASE,
    "CLOSET_ATTACK_TOKEN_A": TOKEN_A,
    "CLOSET_ATTACK_TOKEN_B": TOKEN_B,
}
WITH_BLOB = {**ENV, "CLOSET_ATTACK_BLOB_TOKEN": BLOB_TOKEN}
DELEGATION = base64.urlsafe_b64encode(b'{"storeId":"store_abc"}').decode() + ".sig"


class World:
    """The web app and the Blob store. `flaws` names the rules not enforced."""

    def __init__(self, *flaws: str) -> None:
        self.flaws = set(flaws)
        self.now = NOW
        self.files: dict[str, bytes] = {}
        self.garments: dict[str, dict] = {}
        self.links: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.requests: list[httpx.Request] = []

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "staging.coolhunter.app":
            return self.web(request)
        return self.blob(request)

    # --- the web app

    def web(self, request: httpx.Request) -> httpx.Response:
        owner = OWNERS.get(request.headers.get("authorization", ""))
        if owner is None:
            return httpx.Response(401)
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        if path == "/api/closet/status":
            return httpx.Response(200, json={"enabled": "closet-off" not in self.flaws})
        if path == "/api/closet/garments" and method == "POST":
            made = []
            for _ in range(body["count"]):
                ident = f"id{len(self.garments)}"
                upload = f"closet-uploads/{owner}/{ident}"
                self.garments[ident] = {
                    "owner": owner,
                    "path": upload,
                    "reading": "reserved",
                }
                made.append({"id": ident, "upload_path": upload})
            return httpx.Response(201, json={"garments": made})
        if path == "/api/closet/upload":
            return self.sign(owner, body["payload"]["pathname"])
        if path == "/api/closet/garments/queue":
            for ident in body["ids"]:
                self.read(ident)
            return httpx.Response(200, json={"queued": body["ids"]})
        if path == "/api/closet":
            mine = [
                {"id": i, **{k: g[k] for k in ("reading",)}}
                for i, g in self.garments.items()
                if g["owner"] == owner and g["reading"] != "reserved"
            ]
            return httpx.Response(200, json={"garments": mine})
        parts = path.split("/")
        ident = parts[4]
        garment = self.garments.get(ident)
        if garment is None or garment["owner"] != owner:
            return httpx.Response(404)
        if method == "DELETE":
            if "keeps-garments" in self.flaws:
                return httpx.Response(502)
            del self.garments[ident]
            self.deleted.append(ident)
            return httpx.Response(204)
        picture = garment.get("picture")
        if picture is None:
            return httpx.Response(404)
        return httpx.Response(200, content=picture)

    def sign(self, owner: str, pathname: str) -> httpx.Response:
        reserved = any(
            g["path"] == pathname and g["owner"] == owner and g["reading"] == "reserved"
            for g in self.garments.values()
        )
        if not reserved or pathname in self.files:
            return httpx.Response(403)
        signature = f"sig{len(self.links)}"
        lifetime = 3600 if "long-link" in self.flaws else 120
        self.links[signature] = {"pathname": pathname, "until": self.now + lifetime}
        return httpx.Response(
            200,
            json={
                "type": "blob.generate-presigned-url",
                "presignedUrlPayload": {
                    "delegationToken": DELEGATION,
                    "signature": signature,
                    "params": {}
                    if "unstated-expiry" in self.flaws
                    else {
                        "vercel-blob-valid-until": str(
                            int((self.now + lifetime) * 1000)
                        )
                    },
                },
            },
        )

    def read(self, ident: str) -> None:
        garment = self.garments[ident]
        content = self.files.pop(garment["path"], None)
        if content is None:
            garment["reading"] = "failed"
        elif content.startswith(b"\xff\xd8") or "reads-anything" in self.flaws:
            garment["reading"] = "ready"
            garment["picture"] = b"cut:" + content
        else:
            garment["reading"] = "needs_retake"

    # --- the Blob store

    def blob(self, request: httpx.Request) -> httpx.Response:
        query = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        link = self.links.get(query.get("vercel-blob-signature", ""))
        if "broken" in self.flaws and request.method != "PUT":
            return httpx.Response(500)
        authorised = request.headers.get("authorization") == f"Bearer {BLOB_TOKEN}"
        if request.method == "GET":
            target = query.get("url", str(request.url))
            pathname = urlparse(target).path.lstrip("/")
            if authorised:
                found = self.files.get(pathname)
                if found is None or "no-control" in self.flaws:
                    return httpx.Response(404)
                return httpx.Response(200, content=found)
            if "link-reads" in self.flaws:
                return httpx.Response(200, content=self.files.get(pathname, b"x"))
            return httpx.Response(404 if "odd-refusal" in self.flaws else 403)
        if request.method in ("DELETE", "POST"):
            if "link-deletes" not in self.flaws:
                return httpx.Response(404 if "odd-refusal" in self.flaws else 403)
            if request.method == "DELETE":
                self.files.pop(query["pathname"], None)
            else:
                for url in json.loads(request.content)["urls"]:
                    self.files.pop(urlparse(url).path.lstrip("/"), None)
            return httpx.Response(200, json={})
        pathname = query["pathname"]
        content = request.content
        if link is None:
            return httpx.Response(403)
        if pathname != link["pathname"] and "any-path" not in self.flaws:
            return httpx.Response(403)
        if self.now > link["until"] and "never-expires" not in self.flaws:
            return httpx.Response(403)
        if pathname in self.files and "overwrite" not in self.flaws:
            if "overwrite-400" in self.flaws:
                return httpx.Response(400, json={"error": {"code": "bad_request"}})
            return httpx.Response(403)
        if len(content) > 10 * 1024 * 1024 and "any-size" not in self.flaws:
            return httpx.Response(400)
        kind = request.headers["x-content-type"]
        if not kind.startswith("image/") and "any-type" not in self.flaws:
            return httpx.Response(400)
        self.files[pathname] = content
        return httpx.Response(200, json={"pathname": pathname})


def run(tmp_path, world, *, env=WITH_BLOB, args=()):
    photo = tmp_path / "garment.jpg"
    photo.write_bytes(PHOTO)
    return at.main(
        ["--photo", str(photo), *args],
        env=env,
        transport=httpx.MockTransport(world),
        clock=lambda: world.now,
        sleep=world.sleep,
    )


def results(output: str) -> dict[str, str]:
    """check name -> PASS or FAIL"""
    return {
        row[6:].split(":")[0]: row[:4]
        for row in output.splitlines()
        if row.startswith(("PASS  ", "FAIL  "))
    }


def failed(output: str) -> set[str]:
    return {name for name, outcome in results(output).items() if outcome == "FAIL"}


def test_a_store_that_holds_its_limits_passes_every_check(tmp_path, capsys):
    world = World()

    code = run(tmp_path, world)

    out = capsys.readouterr().out
    assert failed(out) == set(), out
    assert code == 0
    assert set(results(out)) == {
        "another path",
        "reuse after upload",
        "after expiry",
        "11 MB file",
        "text file",
        "text labelled image/jpeg",
        "link used to read",
        "link used to delete",
        "other account's files",
    }


def test_it_removes_what_it_made_and_prints_no_secret(tmp_path, capsys):
    world = World()

    run(tmp_path, world)

    out = capsys.readouterr()
    assert world.garments == {}
    for secret in (TOKEN_A, TOKEN_B, BLOB_TOKEN, DELEGATION, "sig0"):
        assert secret not in out.out + out.err


def test_the_session_token_never_reaches_the_blob_store(tmp_path):
    world = World()

    run(tmp_path, world, env={**WITH_BLOB, "CLOSET_ATTACK_BYPASS": "bypass-value"})

    for request in world.requests:
        if request.url.host == "staging.coolhunter.app":
            assert request.headers["x-vercel-protection-bypass"] == "bypass-value"
        else:
            # the store's own token goes only with the controls, never with a link
            if "vercel-blob-signature" in str(request.url):
                assert "authorization" not in request.headers
            else:
                assert request.method == "GET"
                assert request.headers["authorization"] == f"Bearer {BLOB_TOKEN}"
            assert "x-vercel-protection-bypass" not in request.headers
            assert request.url.host.endswith(("vercel.com", ".blob.vercel-storage.com"))


@pytest.mark.parametrize(
    ("flaw", "check"),
    [
        ("any-path", "another path"),
        ("overwrite", "reuse after upload"),
        ("never-expires", "after expiry"),
        ("any-size", "11 MB file"),
        ("any-type", "text file"),
        ("reads-anything", "text labelled image/jpeg"),
        ("link-reads", "link used to read"),
        ("link-deletes", "link used to delete"),
    ],
)
def test_each_broken_limit_is_reported(tmp_path, capsys, flaw, check):
    code = run(tmp_path, World(flaw))

    assert code == 1
    assert check in failed(capsys.readouterr().out)


def test_a_write_to_the_other_account_is_seen_afterwards(tmp_path, capsys):
    code = run(tmp_path, World("any-path"))

    assert code == 1
    assert "other account's files" in failed(capsys.readouterr().out)


def test_a_server_error_is_not_a_refusal(tmp_path, capsys):
    code = run(tmp_path, World("broken"))

    assert code == 1
    assert {"link used to read", "link used to delete"} <= failed(
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "env",
    [{k: v for k, v in ENV.items() if k != name} for name in ENV]
    + [
        {**ENV, "CLOSET_ATTACK_TOKEN_B": TOKEN_A},
        # another token of the same person
        {**ENV, "CLOSET_ATTACK_TOKEN_B": jwt(NOW + 1900, "user_a")},
        {**ENV, "CLOSET_ATTACK_TOKEN_A": jwt(NOW + 60)},
        {**ENV, "CLOSET_ATTACK_TOKEN_A": "not-a-token"},
        {**ENV, "CLOSET_ATTACK_BASE_URL": "http://staging.coolhunter.app"},
    ],
)
def test_it_will_not_start_without_two_lasting_accounts(tmp_path, env):
    world = World()

    with pytest.raises(SystemExit) as stop:
        run(tmp_path, world, env=env)

    assert stop.value.code == 2
    assert world.requests == []


def test_read_probes_without_a_control_do_not_pass(tmp_path, capsys):
    code = run(tmp_path, World(), env=ENV)

    out = capsys.readouterr().out
    assert code == 1
    assert failed(out) == {"link used to read"}
    assert "CLOSET_ATTACK_BLOB_TOKEN" in out


def test_a_control_that_does_not_read_fails_the_read_check(tmp_path, capsys):
    code = run(tmp_path, World("no-control"))

    assert code == 1
    assert failed(capsys.readouterr().out) == {"link used to read"}


def test_an_answer_that_is_no_refusal_fails_with_its_code(tmp_path, capsys):
    code = run(tmp_path, World("odd-refusal"))

    out = capsys.readouterr().out
    assert code == 1
    assert failed(out) == {"link used to read", "link used to delete"}
    assert "404" in out


def test_a_400_is_a_refusal_only_for_size_and_type(tmp_path, capsys):
    code = run(tmp_path, World("overwrite-400"))

    out = capsys.readouterr().out
    assert code == 1
    assert failed(out) == {"reuse after upload"}
    assert "400 bad_request" in out


@pytest.mark.parametrize("flaw", ["long-link", "unstated-expiry"])
def test_a_link_that_may_live_too_long_fails_without_waiting(tmp_path, capsys, flaw):
    world = World(flaw)

    code = run(tmp_path, world)

    assert code == 1
    assert "after expiry" in failed(capsys.readouterr().out)
    assert world.now - NOW < 60


def test_garments_left_behind_are_named_and_fail_the_run(tmp_path, capsys):
    world = World("keeps-garments")

    code = run(tmp_path, world)

    out = capsys.readouterr().out
    assert code == 1
    assert failed(out) == set()
    assert all(ident in out for ident in world.garments)


def test_an_unexpected_answer_is_exit_2(tmp_path, capsys):
    world = World()
    world.sign = lambda owner, pathname: httpx.Response(200, json={"odd": 1})

    assert run(tmp_path, world) == 2
    assert "KeyError" in capsys.readouterr().err


def test_it_stops_when_the_closet_is_off_for_an_account(tmp_path):
    world = World("closet-off")

    with pytest.raises(SystemExit) as stop:
        run(tmp_path, world)

    assert stop.value.code == 2
    assert world.garments == {}


@pytest.mark.parametrize(
    ("host", "args", "allowed"),
    [
        ("staging.coolhunter.app", (), True),
        ("localhost", (), True),
        ("127.0.0.1", (), True),
        ("coolhunter.app", (), False),
        ("www.coolhunter.app", (), False),
        ("coolhunter.vercel.app", (), False),
        ("evil-staging.coolhunter.app.example", (), False),
        ("coolhunter-ab12-team.vercel.app", (), False),
        (
            "coolhunter-ab12-team.vercel.app",
            ("--preview-host", "coolhunter-ab12-team.vercel.app"),
            True,
        ),
        (
            "coolhunter-ab12-team.vercel.app",
            ("--preview-host", "other.vercel.app"),
            False,
        ),
        ("coolhunter.app", ("--preview-host", "coolhunter.app"), False),
        ("coolhunter.app", ("--production",), True),
    ],
)
def test_a_production_host_needs_the_explicit_flag(host, args, allowed):
    options = at.parser().parse_args(["--photo", "x", *args])

    assert (at.refusal(f"https://{host}", options) is None) is allowed
