"""The closet's routes over ASGI, with two signed-in people.

The container's adapters are in-memory fakes, except the ClerkVerifier: it is the
real one, checking tokens signed with a test RSA key.
"""

import asyncio
import json
import time
import uuid
from datetime import timedelta

import httpx
import jwt
import pytest
from coolhunter_api.application.conversation_key import user_key
from coolhunter_api.application.ports import cutout_path, upload_path
from coolhunter_api.container import ShopperContainer
from coolhunter_api.domain.closet import Garment
from coolhunter_api.entrypoints.shopper_api import create_shopper_app
from coolhunter_api.infrastructure.clerk_auth import ClerkVerifier
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    NOW,
    OTHER_OWNER,
    OWNER,
    FakeClock,
    FakeFaceAnalyser,
    FakeGarmentCutter,
    FakeGarmentReader,
    FakeSelfieInbox,
    InMemoryClosetFiles,
    InMemoryClosetStore,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
    InMemoryProfileStore,
    ScriptedIntentReader,
    ScriptedStylist,
)
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError

ISSUER = "https://example-frontend.clerk.accounts.test"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
APP = "https://shopper.example.com"
SECRET = "k" * 32
CRON = "c" * 32
READ = "r" * 32
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

ALICE, BOB = OWNER, OTHER_OWNER
MINE = "11111111-1111-4111-8111-111111111111"
THEIRS = "22222222-2222-4222-8222-222222222222"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


def key_of(sub: str) -> str:
    return user_key(sub, SECRET)


def bearer(sub: str = ALICE) -> dict:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "sub": sub,
        "sid": "sess_1",
        "azp": APP,
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + 60,
    }
    token = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})
    return {"authorization": f"Bearer {token}"}


def secret(value: str) -> dict:
    return {"authorization": f"Bearer {value}"}


def _jwks_client() -> httpx.Client:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    keys = {"keys": [public | {"kid": "k1", "use": "sig", "alg": "RS256"}]}
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=keys))
    )


def settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql://shopper:pw@db.invalid:5432/shopper",
        "user_key_secret": SECRET,
        "clerk_issuer": ISSUER,
        "clerk_authorized_parties": [APP],
        "cron_secret": CRON,
        "closet_read_secret": READ,
        "closet_enabled": True,
        "blob_store_id": "teststore",
    } | overrides
    return Settings(_env_file=None, **values)


class Store(InMemoryClosetStore):
    """Records every call, so a test can tell that none was made."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def __getattribute__(self, name):
        value = super().__getattribute__(name)
        if not name.startswith("_") and callable(value):
            super().__getattribute__("calls").append(name)
        return value


class Files(InMemoryClosetFiles):
    def __init__(self) -> None:
        super().__init__()
        self.fetched: list[str] = []

    async def photo(self, user_key, garment_id):
        self.fetched.append(garment_id)
        return await super().photo(user_key, garment_id)


class Rig:
    def __init__(self, **setting_overrides) -> None:
        self.store = Store()
        self.files = Files()
        self.cutter = FakeGarmentCutter()
        c = self.container = ShopperContainer()
        c.platform.settings.override(settings(**setting_overrides))
        c.platform.clock.override(FakeClock(NOW))
        a = c.adapters
        a.profiles.override(InMemoryProfileStore())
        a.conversations.override(InMemoryConversationHistory())
        a.studies.override(InMemoryColourStudyStore())
        a.conversation_blobs.override(InMemoryConversationBlobs())
        a.selfie_inbox.override(FakeSelfieInbox())
        a.face_analyser.override(FakeFaceAnalyser())
        a.intent_reader.override(ScriptedIntentReader(()))
        a.stylist.override(ScriptedStylist())
        a.closet.override(self.store)
        a.closet_files.override(self.files)
        a.garment_cutter.override(self.cutter)
        a.garment_reader.override(FakeGarmentReader())
        a.clerk_verifier.override(
            ClerkVerifier(
                issuer=ISSUER,
                jwks_url=JWKS_URL,
                authorized_parties=[APP],
                http_client=_jwks_client(),
            )
        )

    def call(self, method, path, **kwargs) -> httpx.Response:
        async def go():
            app = create_shopper_app(self.container)
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://t"
                ) as client:
                    return await client.request(method, path, **kwargs)

        return asyncio.run(go())

    def seed(
        self, sub, garment_id, *, reading="ready", cutout=True, photo=False, **more
    ) -> None:
        key = key_of(sub)
        garment = Garment(
            id=garment_id,
            reading=reading,
            cutout=cutout_path(key, garment_id) if cutout else None,
            created_at=NOW,
            **more,
        )
        asyncio.run(
            self.store.reserve(key, [garment], NOW.date(), daily=1000, closet=1000)
        )
        if cutout:
            asyncio.run(self.files.save_cutout(key, garment_id, b"picture"))
        if photo:
            self.files.put_photo(key, garment_id, b"photo")
        self.store.calls.clear()

    def stored(self, sub, garment_id) -> Garment:
        return asyncio.run(self.store.garment(key_of(sub), garment_id))

    def seen(self, sub) -> list[dict]:
        response = self.call("GET", "/v1/closet", headers=bearer(sub))
        return response.json()["garments"]


ROUTES = [
    ("GET", "/v1/closet/status", None),
    ("GET", "/v1/closet", None),
    ("POST", "/v1/closet/garments", {"count": 1}),
    ("POST", "/v1/closet/uploads/check", {"pathname": "closet-uploads/x/y"}),
    ("POST", "/v1/closet/garments/queue", {"ids": [MINE]}),
    ("POST", f"/v1/closet/garments/{MINE}/retake", {"is_print": False}),
    ("POST", "/v1/closet/answers", {"still_wears": {MINE: True}}),
    ("PATCH", f"/v1/closet/garments/{MINE}", {"keep_anyway": True}),
    ("DELETE", f"/v1/closet/garments/{MINE}", None),
    ("GET", f"/v1/closet/garments/{MINE}/picture", None),
    ("PUT", "/v1/closet/pictures", {"keep": True, "wording": 1}),
    ("PUT", "/v1/closet/roles/white_shirt", {"shown": False}),
]

# each names one garment of the closet of `sub`
ROUTES_WITH_ID = {
    "upload": lambda i, sub: (
        "POST",
        "/v1/closet/uploads/check",
        {"pathname": upload_path(key_of(sub), i)},
    ),
    "queue": lambda i, sub: ("POST", "/v1/closet/garments/queue", {"ids": [i]}),
    "retake": lambda i, sub: (
        "POST",
        f"/v1/closet/garments/{i}/retake",
        {"is_print": True},
    ),
    "still_wears": lambda i, sub: (
        "POST",
        "/v1/closet/answers",
        {"still_wears": {i: True}},
    ),
    "fit": lambda i, sub: ("POST", "/v1/closet/answers", {"fit": {i: "poor"}}),
    "checked": lambda i, sub: ("POST", "/v1/closet/answers", {"checked": [i]}),
    "change": lambda i, sub: (
        "PATCH",
        f"/v1/closet/garments/{i}",
        {"keep_anyway": True},
    ),
    "remove": lambda i, sub: ("DELETE", f"/v1/closet/garments/{i}", None),
    "picture": lambda i, sub: ("GET", f"/v1/closet/garments/{i}/picture", None),
}


def two_closets(**overrides) -> Rig:
    rig = Rig(**overrides)
    rig.seed(ALICE, MINE, reading="failed")
    rig.seed(BOB, THEIRS, reading="failed", photo=True)
    return rig


def untouched(rig: Rig) -> tuple:
    return (
        rig.stored(BOB, THEIRS),
        dict(rig.files.photos),
        dict(rig.files.cutouts),
    )


# --- sign-in and the flag


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_no_token_is_401(clean_env, method, path, body):
    rig = Rig()

    response = rig.call(method, path, json=body)

    assert response.status_code == 401
    assert response.json()["type"] == "unauthorized"
    assert rig.store.calls == []


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_off_is_404_except_status(clean_env, method, path, body):
    rig = Rig(closet_enabled=False)
    rig.seed(ALICE, MINE)

    response = rig.call(method, path, json=body, headers=bearer())

    if path.endswith("/status"):
        assert response.status_code == 200
        assert response.json() == {"enabled": False, "to_check": 0}
    else:
        assert response.status_code == 404
        assert response.json()["type"] == "not-found"
    assert rig.store.calls == []


def test_off_answers_404_to_a_body_that_would_not_validate(clean_env):
    response = Rig(closet_enabled=False).call(
        "POST", "/v1/closet/garments", json={"nonsense": 1}, headers=bearer()
    )

    assert response.status_code == 404


def test_listed_account_has_it_while_it_is_off_for_others(clean_env):
    rig = Rig(closet_enabled=False, closet_account_ids=(ALICE,))
    rig.seed(ALICE, MINE)

    mine = rig.call("GET", "/v1/closet/status", headers=bearer(ALICE))
    theirs = rig.call("GET", "/v1/closet/status", headers=bearer(BOB))

    assert mine.json() == {"enabled": True, "to_check": 1}
    assert theirs.json() == {"enabled": False, "to_check": 0}
    assert rig.call("GET", "/v1/closet", headers=bearer(ALICE)).status_code == 200
    assert rig.call("GET", "/v1/closet", headers=bearer(BOB)).status_code == 404


# --- ownership


@pytest.mark.parametrize("name", ROUTES_WITH_ID)
def test_foreign_and_unknown_ids_answer_the_same_404(clean_env, name):
    rig = two_closets()
    before = untouched(rig)
    answers = []
    for garment_id, owner in ((THEIRS, BOB), (UNKNOWN, ALICE)):
        method, path, body = ROUTES_WITH_ID[name](garment_id, owner)
        response = rig.call(method, path, json=body, headers=bearer(ALICE))
        answers.append((response.status_code, response.json()))

    assert answers[0] == answers[1]
    assert answers[0][0] == 404
    assert answers[0][1]["type"] == "garment-not-found"
    assert untouched(rig) == before


@pytest.mark.parametrize("name", [n for n in ROUTES_WITH_ID if n != "upload"])
@pytest.mark.parametrize(
    "odd", ["not-an-id", "AAAAAAAA-1111-4111-8111-111111111111", "a\x00b", MINE + "\n"]
)
def test_an_odd_id_is_404_without_a_query(clean_env, name, odd):
    rig = two_closets()
    method, path, body = ROUTES_WITH_ID[name](odd, ALICE)
    path = path.replace("\x00", "%00").replace("\n", "%0A")

    response = rig.call(method, path, json=body, headers=bearer())

    assert response.status_code == 404
    assert rig.store.calls == []


@pytest.mark.parametrize(
    "odd", ["\x00", "%2F..", "AAAAAAAA-1111-4111-8111-111111111111", MINE + "\x00"]
)
def test_an_odd_upload_path_is_404_without_a_query(clean_env, odd):
    rig = Rig()

    response = rig.call(
        "POST",
        "/v1/closet/uploads/check",
        json={"pathname": f"closet-uploads/{key_of(ALICE)}/{odd}"},
        headers=bearer(),
    )

    assert response.status_code == 404
    assert rig.store.calls == []


def test_the_answers_to_a_foreign_id_leave_the_other_closet_unchanged(clean_env):
    rig = two_closets()
    before = rig.stored(BOB, THEIRS), rig.stored(ALICE, MINE)

    response = rig.call(
        "POST",
        "/v1/closet/answers",
        json={"still_wears": {MINE: True, THEIRS: False}, "checked": [THEIRS]},
        headers=bearer(),
    )

    assert response.status_code == 404
    assert (rig.stored(BOB, THEIRS), rig.stored(ALICE, MINE)) == before


# --- the routes


def test_each_person_sees_only_their_own(clean_env):
    rig = two_closets()

    assert [g["id"] for g in rig.seen(ALICE)] == [MINE]
    assert [g["id"] for g in rig.seen(BOB)] == [THEIRS]


def test_reserve_upload_check_and_queue(clean_env):
    rig = Rig()

    response = rig.call(
        "POST", "/v1/closet/garments", json={"count": 2}, headers=bearer()
    )

    assert response.status_code == 201
    first, second = response.json()["garments"]
    assert first["upload_path"] == upload_path(key_of(ALICE), first["id"])
    checked = rig.call(
        "POST",
        "/v1/closet/uploads/check",
        json={"pathname": first["upload_path"]},
        headers=bearer(),
    )
    assert (checked.status_code, checked.content) == (204, b"")
    queued = rig.call(
        "POST",
        "/v1/closet/garments/queue",
        json={"ids": [first["id"], second["id"]]},
        headers=bearer(),
    )
    assert queued.json() == {"queued": [first["id"], second["id"]]}


@pytest.mark.parametrize("count", [0, 41])
def test_queue_takes_1_to_40_ids(clean_env, count):
    rig = Rig()

    response = rig.call(
        "POST",
        "/v1/closet/garments/queue",
        json={"ids": [str(uuid.uuid4()) for _ in range(count)]},
        headers=bearer(),
    )

    assert response.status_code == 422
    assert rig.store.calls == []


def test_retake(clean_env):
    rig = two_closets()

    response = rig.call(
        "POST",
        f"/v1/closet/garments/{MINE}/retake",
        json={"is_print": True},
        headers=bearer(),
    )

    assert response.status_code == 201
    new = response.json()
    assert new["upload_path"] == upload_path(key_of(ALICE), new["id"])
    assert rig.stored(ALICE, new["id"]).allow_print


def test_answers_change_and_delete(clean_env):
    rig = two_closets()

    answered = rig.call(
        "POST",
        "/v1/closet/answers",
        json={"still_wears": {MINE: True}, "fit": {MINE: "good"}, "checked": [MINE]},
        headers=bearer(),
    )
    changed = rig.call(
        "PATCH",
        f"/v1/closet/garments/{MINE}",
        json={"type": "jeans", "color": "navy", "pattern": "plain"},
        headers=bearer(),
    )
    removed = rig.call("DELETE", f"/v1/closet/garments/{MINE}", headers=bearer())

    assert answered.json()["garments"][0]["owner"]["still_wears"]["value"] is True
    assert changed.json()["garments"][0]["kind"]["type"] == "jeans"
    assert (removed.status_code, removed.content) == (204, b"")
    assert rig.seen(ALICE) == []
    assert cutout_path(key_of(ALICE), MINE) not in rig.files.cutouts


def test_picture(clean_env):
    rig = two_closets()

    response = rig.call("GET", f"/v1/closet/garments/{MINE}/picture", headers=bearer())

    assert response.status_code == 200
    assert response.content == b"picture"
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_cutout_whose_file_is_gone_is_not_found_and_the_closet_still_shows(
    clean_env,
):
    rig = two_closets()
    rig.files.cutouts.clear()

    picture = rig.call("GET", f"/v1/closet/garments/{MINE}/picture", headers=bearer())
    view = rig.call("GET", "/v1/closet", headers=bearer())

    assert picture.status_code == 404
    assert view.status_code == 200
    assert [g["id"] for g in view.json()["garments"]] == [MINE]


def test_pictures_and_roles(clean_env):
    rig = two_closets()

    refused = rig.call(
        "PUT",
        "/v1/closet/pictures",
        json={"keep": False, "wording": 1},
        headers=bearer(),
    )
    hidden = rig.call(
        "PUT",
        "/v1/closet/roles/white_shirt",
        json={"shown": False},
        headers=bearer(),
    )
    unknown = rig.call(
        "PUT", "/v1/closet/roles/nope", json={"shown": False}, headers=bearer()
    )

    assert refused.json()["keep_pictures"] is False
    assert hidden.json()["roles"]["white_shirt"] is False
    assert unknown.status_code == 422
    assert list(rig.files.cutouts) == [cutout_path(key_of(BOB), THEIRS)]


# --- what is refused


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/v1/closet/garments", {"count": 1, "user_key": BOB}),
        ("POST", "/v1/closet/uploads/check", {"pathname": "p", "owner": BOB}),
        ("POST", "/v1/closet/garments/queue", {"ids": [MINE], "user_key": BOB}),
        ("POST", f"/v1/closet/garments/{MINE}/retake", {"is_print": False, "x": 1}),
        ("POST", "/v1/closet/answers", {"user_key": BOB}),
        ("PATCH", f"/v1/closet/garments/{MINE}", {"cutout": "x"}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": 1, "x": 1}),
        ("PUT", "/v1/closet/roles/white_shirt", {"shown": False, "x": 1}),
    ],
)
def test_extra_fields_are_refused(clean_env, method, path, body):
    rig = Rig()

    response = rig.call(method, path, json=body, headers=bearer())

    assert response.status_code == 422
    assert response.json()["detail"] == ""
    assert rig.store.calls == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/v1/closet/answers", {"still_wears": {MINE: "yes"}}),
        ("POST", "/v1/closet/answers", {"still_wears": {MINE: 1}}),
        ("POST", "/v1/closet/answers", {"still_wears": {MINE: "false"}}),
        ("POST", "/v1/closet/garments", {"count": "1"}),
        ("POST", "/v1/closet/garments", {"count": True}),
        ("POST", f"/v1/closet/garments/{MINE}/retake", {"is_print": "no"}),
        ("PUT", "/v1/closet/pictures", {"keep": "false", "wording": 1}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": 0}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": "1"}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": 2}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": True}),
        ("PUT", "/v1/closet/pictures", {"keep": True, "wording": 1.0}),
        ("PUT", "/v1/closet/roles/white_shirt", {"shown": 0}),
    ],
)
def test_loose_input_is_refused(clean_env, method, path, body):
    rig = two_closets()

    response = rig.call(method, path, json=body, headers=bearer())

    assert response.status_code == 422
    assert rig.store.calls == []


@pytest.mark.parametrize("field", ["still_wears", "fit", "checked"])
def test_answers_are_bounded_at_200(clean_env, field):
    rig = Rig()
    ids = [str(uuid.uuid4()) for _ in range(201)]
    value = {
        "still_wears": dict.fromkeys(ids, True),
        "fit": dict.fromkeys(ids, "good"),
        "checked": ids,
    }[field]

    response = rig.call(
        "POST", "/v1/closet/answers", json={field: value}, headers=bearer()
    )

    assert response.status_code == 422
    assert rig.store.calls == []


def _closet_of_200(rig: Rig) -> None:
    garments = [Garment(id=str(uuid.uuid4()), created_at=NOW) for _ in range(200)]
    asyncio.run(
        rig.store.reserve(
            # yesterday, so that today's allowance is untouched
            key_of(ALICE),
            garments,
            NOW.date() - timedelta(days=1),
            daily=1000,
            closet=1000,
        )
    )


def test_limits_answer_409_with_their_code(clean_env):
    full, spent = Rig(), Rig()
    _closet_of_200(full)

    def reserve(rig, count):
        return rig.call(
            "POST", "/v1/closet/garments", json={"count": count}, headers=bearer()
        )

    assert [reserve(spent, 40).status_code for _ in range(2)] == [201, 201]
    daily = reserve(spent, 40)
    closet = reserve(full, 1)

    assert (daily.status_code, daily.json()["type"]) == (409, "daily-limit-reached")
    assert (closet.status_code, closet.json()["type"]) == (409, "closet-full")


# --- the internal read


def internal(rig, garment_id=MINE, headers=None):
    return rig.call(
        "POST",
        "/internal/closet/read",
        json={"garment_id": garment_id},
        headers=secret(READ) if headers is None else headers,
    )


def test_internal_read(clean_env):
    rig = Rig()
    rig.seed(ALICE, MINE, reading="queued", cutout=False, photo=True)

    for headers in (
        {},
        secret(CRON),
        secret(READ + "x"),
        bearer(),
        {"authorization": READ},
    ):
        response = internal(rig, headers=headers)
        assert (response.status_code, response.json()["type"]) == (401, "unauthorized")
    assert rig.store.calls == []

    response = internal(rig)

    assert (response.status_code, response.json()) == (200, {"outcome": "done"})
    assert rig.stored(ALICE, MINE).reading == "ready"


def test_internal_read_works_while_the_closet_is_off(clean_env):
    # listed accounts use it then, and the reading has no account to check
    response = internal(Rig(closet_enabled=False), UNKNOWN)

    assert response.json() == {"outcome": "done"}


@pytest.mark.parametrize("unset", [None, ""])
def test_internal_read_is_404_without_a_secret(clean_env, unset):
    rig = Rig(closet_read_secret=unset)

    for headers in ({}, secret(""), secret(CRON)):
        assert internal(rig, headers=headers).status_code == 404
    assert rig.store.calls == []


def test_internal_read_of_an_odd_id_is_404_without_a_query(clean_env):
    rig = Rig()

    response = internal(rig, "a\x00b")

    assert response.status_code == 404
    assert rig.store.calls == []


def test_a_busy_claim_is_retry_without_fetching_the_photo(clean_env):
    rig = Rig(closet_reads_at_once=1)
    rig.seed(ALICE, MINE, reading="queued", cutout=False, photo=True)
    rig.seed(BOB, THEIRS, reading="queued", cutout=False, photo=True)
    lease = timedelta(minutes=5)
    asyncio.run(rig.store.claim(THEIRS, NOW, lease=lease, at_once=1))

    response = internal(rig)

    assert response.json() == {"outcome": "retry"}
    assert rig.files.fetched == []
    assert rig.cutter.calls == []


# --- settings and wiring


def test_same_secret_for_both_is_refused_at_start(clean_env):
    with pytest.raises(ValidationError) as refused:
        settings(cron_secret=READ)

    assert READ not in str(refused.value)


def test_the_read_secret_comes_from_either_name(clean_env):
    clean_env.setenv("CLOSET_READ_SECRET", READ)

    assert Settings(_env_file=None).closet_read_secret.get_secret_value() == READ


@pytest.mark.parametrize(
    "given", [f"{ALICE}, {BOB}", json.dumps([ALICE, BOB])], ids=["commas", "json"]
)
def test_account_ids_setting(clean_env, given):
    clean_env.setenv("COOLHUNTER_CLOSET_ACCOUNT_IDS", given)

    assert Settings(_env_file=None).closet_account_ids == (ALICE, BOB)


def test_closet_is_off_by_default(clean_env):
    defaults = Settings(_env_file=None)

    assert defaults.closet_enabled is False
    assert defaults.closet_account_ids == ()
    assert defaults.closet_read_secret is None


def test_reads_at_once_setting(clean_env):
    assert Settings(_env_file=None).closet_reads_at_once == 3

    clean_env.setenv("COOLHUNTER_CLOSET_READS_AT_ONCE", "7")
    rig = Rig()
    assert rig.container.read_garment()._at_once == 7

    clean_env.setenv("COOLHUNTER_CLOSET_READS_AT_ONCE", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


# --- the privacy promises, as wired


def test_forgetting_the_profile_forgets_the_closet(clean_env):
    rig = two_closets()

    response = rig.call("DELETE", "/v1/profile", headers=bearer())

    assert response.status_code == 204
    assert rig.seen(ALICE) == []
    assert [g["id"] for g in rig.seen(BOB)] == [THEIRS]
    assert list(rig.files.cutouts) == [cutout_path(key_of(BOB), THEIRS)]


def test_the_daily_purge_sweeps_the_closet(clean_env):
    rig = Rig()
    rig.container.platform.clock.override(FakeClock(NOW + timedelta(days=2)))
    rig.seed(ALICE, MINE, photo=True)

    response = rig.call("POST", "/internal/purge", headers=secret(CRON))

    assert response.status_code == 200
    assert response.json()["closet_files"] == 2
    assert rig.files.photos == {} and rig.files.cutouts == {}
    assert rig.stored(ALICE, MINE).cutout is None
