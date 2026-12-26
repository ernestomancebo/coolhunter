"""The slim shopper app over ASGI: Clerk sign-in, the streamed chat, history, purge.

The container's adapters are in-memory fakes, except the ClerkVerifier: it is
the real one, checking tokens signed with a test RSA key against a JWKS served
over httpx.MockTransport.
"""

import asyncio
import json
import time
from datetime import timedelta
from decimal import Decimal

import httpx
import jwt
import pytest
from coolhunter_api.application.catalog_cache import CachedCatalog
from coolhunter_api.application.colour_study import ASK_JEWELLERY, ASK_SELFIE
from coolhunter_api.application.conversation_key import user_key
from coolhunter_api.application.phrasebook import AS_WRITTEN
from coolhunter_api.application.ports import (
    ColourStudy,
    ConversationMessage,
    Intent,
    StatedBudget,
    StatedFacts,
    StatedSize,
)
from coolhunter_api.container import ShopperContainer
from coolhunter_api.domain.catalog import CatalogPage, CatalogProduct, CatalogVariant
from coolhunter_api.domain.fragrance import FragranceLookup, FragranceProfile
from coolhunter_api.domain.profile import CountryFact, Profile
from coolhunter_api.entrypoints.shopper_api import create_shopper_app
from coolhunter_api.entrypoints.shopper_graph import SEARCH_SOON
from coolhunter_api.infrastructure.clerk_auth import ClerkVerifier
from coolhunter_api.infrastructure.vercel_oidc import oidc_token_source
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    InvalidPhoto,
    NoFaceFound,
    PhotoTooLarge,
    TooDark,
    UpstreamError,
)
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    NOW,
    OTHER_OWNER,
    OWNER,
    FakeCatalog,
    FakeClock,
    FakeFaceAnalyser,
    FakeFragranceDiscovery,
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

ISSUER = "https://example-frontend.clerk.accounts.test"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
APP = "https://shopper.example.com"
SECRET = "k" * 32
CRON = "c" * 32
DATABASE_URL = "postgresql://shopper:pw@db.invalid:5432/shopper"
SELFIE = f"selfies/{OWNER}/0b7c-4d.jpg"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SIZE_M = Intent(
    kind="profile",
    facts=StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),)),
)

FIND_LINEN = Intent(kind="find", query="white linen shirt")
_PID = "gid://shopify/p/test-1"
_PAGE = CatalogPage(
    products=(
        CatalogProduct(
            id=_PID,
            title="Test shirt",
            image_url=None,
            variants=(
                CatalogVariant(
                    id=f"{_PID}/v1",
                    title="M",
                    price=Decimal("123.45"),
                    currency="USD",
                    available=True,
                    seller="Shop X",
                    url="https://example.test/p",
                    options={"Size": "M"},
                ),
            ),
        ),
    ),
    cursor="c2",
)


def token(sub=OWNER, key=KEY, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "sub": sub,
        "sid": "sess_1",
        "azp": APP,
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + 60,
    } | overrides
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def bearer(sub=OWNER, **overrides) -> dict:
    return {"authorization": f"Bearer {token(sub, **overrides)}"}


def _jwks_client() -> httpx.Client:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    keys = {"keys": [public | {"kid": "k1", "use": "sig", "alg": "RS256"}]}

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json=keys)

    return httpx.Client(transport=httpx.MockTransport(handle))


def settings(**overrides) -> Settings:
    values = {
        "database_url": DATABASE_URL,
        "user_key_secret": SECRET,
        "clerk_issuer": ISSUER,
        "clerk_authorized_parties": [APP],
        "cron_secret": CRON,
        "blob_store_id": "teststore",
    } | overrides
    return Settings(_env_file=None, **values)


class FakeFragranceCatalog:
    def __init__(self):
        self.calls = []
        self.unavailable = False
        self.fragrance = FragranceProfile(
            id="rose-edp",
            house="House",
            name="Rose",
            concentration="EDP",
            accords=("floral",),
        )

    async def search(self, query=None, **params):
        self.calls.append(("search", query))
        if self.unavailable:
            raise FragranceCatalogUnavailable("unavailable")
        return (self.fragrance,)

    async def lookup(self, provider_id, *, label=None):
        self.calls.append(("lookup", provider_id))
        if self.unavailable:
            raise FragranceCatalogUnavailable("unavailable")
        return self.fragrance if provider_id == self.fragrance.id else None

    async def similar(self, profile, **params):
        self.calls.append(("similar", profile.id))
        if self.unavailable:
            raise FragranceCatalogUnavailable("unavailable")
        return ()


class Rig:
    """A ShopperContainer with fakes in every adapter slot but the Clerk verifier."""

    def __init__(self, intents=(SIZE_M,), analyser=None, **setting_overrides) -> None:
        self.clock = FakeClock(NOW)
        self.profiles = InMemoryProfileStore()
        self.conversations = InMemoryConversationHistory()
        self.studies = InMemoryColourStudyStore()
        self.blobs = InMemoryConversationBlobs()
        self.inbox = FakeSelfieInbox()
        self.analyser = analyser or FakeFaceAnalyser()
        self.router = ScriptedIntentReader(intents)
        self.agent = ScriptedStylist()
        self.catalog = FakeCatalog([_PAGE])
        self.fragrance_catalog = FakeFragranceCatalog()
        c = self.container = ShopperContainer()
        c.platform.settings.override(settings(**setting_overrides))
        c.platform.clock.override(self.clock)
        # every fixed line as written, so the replies can be compared
        c.phrases.override(AS_WRITTEN)
        a = c.adapters
        a.profiles.override(self.profiles)
        a.conversations.override(self.conversations)
        a.studies.override(self.studies)
        a.conversation_blobs.override(self.blobs)
        a.selfie_inbox.override(self.inbox)
        a.face_analyser.override(self.analyser)
        a.intent_reader.override(self.router)
        a.stylist.override(self.agent)
        a.catalog.override(self.catalog)
        a.fragrance_catalog.override(self.fragrance_catalog)
        a.closet.override(InMemoryClosetStore())
        a.closet_files.override(InMemoryClosetFiles())
        a.clerk_verifier.override(
            ClerkVerifier(
                issuer=ISSUER,
                jwks_url=JWKS_URL,
                authorized_parties=[APP],
                http_client=_jwks_client(),
            )
        )

    def run(self, scenario):
        async def go():
            app = create_shopper_app(self.container)
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://t"
                ) as client:
                    return await scenario(client)

        return asyncio.run(go())

    def call(self, method, path, **kwargs) -> httpx.Response:
        async def scenario(client):
            return await client.request(method, path, **kwargs)

        return self.run(scenario)

    def chat(self, text="I'm a size M in tops", sub=OWNER, **kwargs):
        return self.call(
            "POST", "/v1/chat", json=chat_body(text, **kwargs), headers=bearer(sub)
        )

    def key(self, sub=OWNER) -> str:
        return user_key(sub, SECRET)

    def messages(self, conversation_id="chat-1", sub=OWNER):
        return asyncio.run(
            self.conversations.load_messages(self.key(sub), conversation_id)
        )


def chat_body(text, id="chat-1", message_id="u1", files=()):
    parts = [{"type": "text", "text": text}] if text else []
    return {
        "id": id,
        "messages": [{"id": message_id, "role": "user", "parts": [*parts, *files]}],
        "trigger": "submit-message",
        "messageId": None,
    }


def events(response: httpx.Response) -> list:
    raw = response.text
    out = []
    for block in raw.split("\n\n")[:-1]:
        payload = block.removeprefix("data: ")
        out.append(payload if payload == "[DONE]" else json.loads(payload))
    return out


def kinds(response: httpx.Response) -> list[str]:
    return [e if e == "[DONE]" else e["type"] for e in events(response)]


def is_problem(response: httpx.Response, status: int, slug: str) -> bool:
    return (
        response.status_code == status
        and response.headers["content-type"] == "application/problem+json"
        and response.json()["type"] == slug
    )


# --- health


def test_healthz_answers_without_a_token_or_the_database(clean_env):
    response = Rig().call("GET", "/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- sign-in


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"authorization": "Bearer"},
        {"authorization": "Bearer "},
        {"authorization": f"Basic {token()}"},
        {"authorization": f"Bearer {token(key=OTHER_KEY)}"},
        {"authorization": f"Bearer {token(exp=int(time.time()) - 60)}"},
        {"authorization": f"Bearer {token(iss='https://evil.example')}"},
        {"authorization": f"Bearer {token(azp='https://evil.example')}"},
        {"authorization": "Bearer not-a-jwt"},
    ],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v1/chat"),
        ("GET", "/v1/conversations"),
        ("POST", "/v1/conversations"),
        ("PATCH", "/v1/conversations/chat-1"),
        ("DELETE", "/v1/conversations/chat-1"),
        ("GET", "/v1/conversations/chat-1/messages"),
        ("POST", "/v1/conversations/chat-1/searches/s-1/pages"),
    ],
)
def test_every_v1_route_needs_a_valid_clerk_session(clean_env, headers, method, path):
    rig = Rig()

    response = rig.call(method, path, headers=headers, json=chat_body("hi"))

    assert is_problem(response, 401, "unauthorized")
    assert response.headers["www-authenticate"] == "Bearer"
    assert rig.router.calls == []


def test_a_rejected_token_is_never_echoed_or_logged(clean_env, capsys, caplog):
    bad = token(key=OTHER_KEY)

    response = Rig().call(
        "POST", "/v1/chat", headers={"authorization": f"Bearer {bad}"}, json={}
    )

    assert response.status_code == 401
    assert bad not in response.text
    captured = capsys.readouterr()
    assert bad not in captured.out + captured.err + caplog.text


# --- the chat


def test_a_facts_turn_streams_the_reply_and_the_profile_card(clean_env):
    rig = Rig([SIZE_M])

    response = rig.chat("I'm a size M in tops")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    assert response.headers["cache-control"] == "no-cache"
    assert kinds(response) == [
        "start",
        "text-start",
        "text-delta",
        "text-end",
        "data-profile",
        "finish",
        "[DONE]",
    ]
    parsed = events(response)
    assert parsed[2]["delta"].startswith("Got it.")
    assert "M" in parsed[4]["data"]["summary"]
    assert rig.router.calls[0][0] == "I'm a size M in tops"


def test_the_first_chat_opens_the_conversation_under_the_body_id(clean_env):
    rig = Rig([SIZE_M])

    response = rig.chat(id="chat-1", message_id="u1")

    conversation = asyncio.run(rig.conversations.get_conversation(rig.key(), "chat-1"))
    assert conversation is not None and conversation.created_at == NOW
    stored = rig.messages("chat-1")
    reply_id = events(response)[0]["messageId"]
    assert [(m.id, m.role) for m in stored] == [("u1", "user"), (reply_id, "assistant")]
    # rows are keyed by the HMAC of the Clerk id, never the id itself
    assert asyncio.run(rig.conversations.list_conversations(OWNER)) == ()


def test_the_next_chat_continues_the_same_conversation(clean_env):
    rig = Rig([SIZE_M])

    async def scenario(client):
        await client.post(
            "/v1/chat", json=chat_body("size M", message_id="u1"), headers=bearer()
        )
        return await client.post(
            "/v1/chat", json=chat_body("and L", message_id="u2"), headers=bearer()
        )

    assert rig.run(scenario).status_code == 200
    assert [m.id for m in rig.messages() if m.role == "user"] == ["u1", "u2"]
    assert len(asyncio.run(rig.conversations.list_conversations(rig.key()))) == 1


def test_a_colour_study_turn_streams_the_study_step_then_takes_the_selfie(clean_env):
    rig = Rig([Intent(kind="colour_study")])
    file = {"type": "file", "mediaType": "image/jpeg", "url": SELFIE}

    async def scenario(client):
        first = await client.post(
            "/v1/chat",
            json=chat_body("find my colours", message_id="u1"),
            headers=bearer(),
        )
        second = await client.post(
            "/v1/chat",
            json=chat_body(None, message_id="u2", files=[file]),
            headers=bearer(),
        )
        return first, second

    first, second = rig.run(scenario)

    assert events(first)[2]["delta"] == ASK_SELFIE
    assert {"type": "data-study", "data": {"step": "awaiting_selfie"}} in events(first)
    assert ASK_JEWELLERY in events(second)[2]["delta"]
    assert {"type": "data-study", "data": {"step": "q_jewellery"}} in events(second)
    # the selfie is taken as the signed-in user's, then deleted
    assert rig.inbox.takes == [(SELFIE, OWNER)]
    assert rig.inbox.deleted == [SELFIE]


def test_a_selfie_of_another_user_is_refused_before_the_turn(clean_env):
    rig = Rig([Intent(kind="colour_study")])
    file = {
        "type": "file",
        "mediaType": "image/jpeg",
        "url": f"selfies/{OTHER_OWNER}/x.jpg",
    }

    response = rig.chat(None, files=[file])

    assert is_problem(response, 422, "invalid-photo")
    assert rig.inbox.takes == []
    assert rig.router.calls == []


def test_another_users_conversation_id_reads_as_not_found(clean_env):
    rig = Rig([SIZE_M])
    rig.chat(id="chat-1", sub=OWNER)

    response = rig.chat("hijack", id="chat-1", sub=OTHER_OWNER)

    assert is_problem(response, 404, "conversation-not-found")
    assert [m.text for m in rig.messages("chat-1") if m.role == "user"] == [
        "I'm a size M in tops"
    ]
    history = rig.call(
        "GET", "/v1/conversations/chat-1/messages", headers=bearer(OTHER_OWNER)
    )
    assert is_problem(history, 404, "conversation-not-found")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"id": "chat-1", "messages": []},
        {"id": "bad id", "messages": [{"id": "u1", "role": "user", "parts": []}]},
    ],
)
def test_a_body_that_is_not_a_chat_request_is_422(clean_env, body):
    response = Rig().call("POST", "/v1/chat", json=body, headers=bearer())

    assert is_problem(response, 422, "invalid-request")


def test_a_body_that_is_not_json_is_422(clean_env):
    response = Rig().call(
        "POST",
        "/v1/chat",
        content=b"{nope",
        headers=bearer() | {"content-type": "application/json"},
    )

    assert is_problem(response, 422, "invalid-request")


def test_an_oversized_body_is_refused(clean_env):
    response = Rig().chat("x" * (2 * 1024 * 1024))

    assert response.status_code == 413


def test_a_turn_that_fails_midway_ends_the_stream_with_an_error_part(clean_env):
    rig = Rig()
    rig.container.adapters.intent_reader.override(
        ScriptedIntentReader(error=RuntimeError("boom: secret detail"))
    )

    response = rig.chat("hi")

    assert response.status_code == 200
    assert kinds(response) == ["start", "error", "[DONE]"]
    assert "secret detail" not in response.text
    assert events(response)[1]["errorText"]


def test_a_store_failure_midway_is_an_error_part_too(clean_env):
    rig = Rig()
    rig.container.adapters.intent_reader.override(
        ScriptedIntentReader(error=UpstreamError("db down"))
    )

    assert kinds(rig.chat("hi")) == ["start", "error", "[DONE]"]


def test_the_requests_oidc_token_reaches_the_gateway_token_source(clean_env):
    seen = []

    class Recording(ScriptedIntentReader):
        async def read(self, text, context):
            seen.append(oidc_token_source({})())
            return await super().read(text, context)

    rig = Rig()
    rig.container.adapters.intent_reader.override(Recording([Intent(kind="help")]))

    response = rig.call(
        "POST",
        "/v1/chat",
        json=chat_body("help"),
        headers=bearer() | {"x-vercel-oidc-token": "oidc-for-this-request"},
    )

    assert response.status_code == 200
    assert seen == ["oidc-for-this-request"]
    # outside the request the token is gone again
    assert oidc_token_source({})() is None


# --- history


def test_conversations_are_created_listed_renamed_archived_and_deleted(clean_env):
    rig = Rig()

    async def scenario(client):
        h = bearer()
        made = await client.post("/v1/conversations", json={"id": "t-1"}, headers=h)
        anon = await client.post("/v1/conversations", headers=h)
        renamed = await client.patch(
            "/v1/conversations/t-1", json={"title": "My colours"}, headers=h
        )
        archived = await client.patch(
            "/v1/conversations/t-1", json={"archived": True}, headers=h
        )
        listed = await client.get("/v1/conversations", headers=h)
        others = await client.get("/v1/conversations", headers=bearer(OTHER_OWNER))
        deleted = await client.delete("/v1/conversations/t-1", headers=h)
        gone = await client.get("/v1/conversations/t-1/messages", headers=h)
        again = await client.delete("/v1/conversations/t-1", headers=h)
        return made, anon, renamed, archived, listed, others, deleted, gone, again

    made, anon, renamed, archived, listed, others, deleted, gone, again = rig.run(
        scenario
    )

    assert made.status_code == 201
    assert made.json() == {
        "id": "t-1",
        "title": None,
        "status": "regular",
        "created_at": NOW.isoformat().replace("+00:00", "Z"),
        "updated_at": NOW.isoformat().replace("+00:00", "Z"),
    }
    assert anon.status_code == 201 and anon.json()["id"]
    assert renamed.status_code == 200 and renamed.json()["title"] == "My colours"
    assert archived.json()["status"] == "archived"
    assert {t["id"] for t in listed.json()["conversations"]} == {
        "t-1",
        anon.json()["id"],
    }
    assert others.json() == {"conversations": []}
    assert deleted.status_code == 204
    assert is_problem(gone, 404, "conversation-not-found")
    assert again.status_code == 204
    # the conversation's files in Blob go with it
    assert (rig.key(), "t-1") in rig.blobs.deleted_conversations


def test_creating_a_conversation_under_another_users_id_is_404(clean_env):
    rig = Rig()
    rig.call("POST", "/v1/conversations", json={"id": "t-1"}, headers=bearer(OWNER))

    response = rig.call(
        "POST", "/v1/conversations", json={"id": "t-1"}, headers=bearer(OTHER_OWNER)
    )

    assert is_problem(response, 404, "conversation-not-found")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/v1/conversations/nope", {"title": "x"}),
        ("PATCH", "/v1/conversations/nope", {"archived": True}),
        ("GET", "/v1/conversations/nope/messages", None),
    ],
)
def test_an_unknown_conversation_is_404(clean_env, method, path, body):
    response = Rig().call(method, path, json=body, headers=bearer())

    assert is_problem(response, 404, "conversation-not-found")


@pytest.mark.parametrize(
    "body",
    [{"title": ""}, {"title": "x" * 201}, {"archived": "maybe"}, {"colour": "red"}],
)
def test_a_bad_conversation_change_is_422(clean_env, body):
    rig = Rig()
    rig.call("POST", "/v1/conversations", json={"id": "t-1"}, headers=bearer())

    response = rig.call("PATCH", "/v1/conversations/t-1", json=body, headers=bearer())

    assert is_problem(response, 422, "invalid-request")


def test_history_returns_ui_messages_with_their_data_parts(clean_env):
    rig = Rig([SIZE_M])
    streamed = rig.chat("I'm a size M in tops", message_id="u1")

    response = rig.call("GET", "/v1/conversations/chat-1/messages", headers=bearer())

    assert response.status_code == 200
    user, reply = response.json()["messages"]
    assert user == {
        "id": "u1",
        "role": "user",
        "parts": [{"type": "text", "text": "I'm a size M in tops"}],
    }
    streamed_events = events(streamed)
    assert reply["id"] == streamed_events[0]["messageId"]
    assert reply["role"] == "assistant"
    assert reply["parts"] == [
        {"type": "text", "text": streamed_events[2]["delta"]},
        streamed_events[4],
    ]


# --- purge


def test_purge_is_off_without_a_cron_secret(clean_env):
    response = Rig(cron_secret=None).call(
        "POST", "/internal/purge", headers={"authorization": f"Bearer {CRON}"}
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"authorization": "Bearer wrong"},
        {"authorization": f"Bearer {CRON}x"},
        {"authorization": CRON},
        bearer(),
    ],
)
def test_purge_needs_the_cron_secret(clean_env, headers):
    rig = Rig()

    response = rig.call("POST", "/internal/purge", headers=headers)

    assert is_problem(response, 401, "unauthorized")
    assert rig.inbox.sweeps == []


def test_purge_drops_idle_conversations_their_files_old_studies_and_stale_selfies(
    clean_env,
):
    rig = Rig()
    rig.inbox.stale = 3
    old = NOW - timedelta(days=31)
    alice, bob = rig.key(OWNER), rig.key(OTHER_OWNER)

    async def seed():
        await rig.conversations.create_conversation(alice, old, conversation_id="old-a")
        await rig.conversations.create_conversation(bob, old, conversation_id="old-b")
        await rig.studies.save(bob, ColourStudy(step="awaiting_selfie", updated_at=old))
        await rig.conversations.create_conversation(alice, old, conversation_id="busy")
        await rig.conversations.append_message(
            alice,
            "busy",
            ConversationMessage(id="m", role="user", text="hi", created_at=NOW),
        )

    asyncio.run(seed())

    response = rig.call(
        "POST", "/internal/purge", headers={"authorization": f"Bearer {CRON}"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "conversations": 2,
        "files_failed": 0,
        "studies": 1,
        "selfies": 3,
        "pending_searches": 0,
        "closet_files": 0,
    }
    assert sorted(rig.blobs.deleted_conversations) == sorted(
        [(alice, "old-a"), (bob, "old-b")]
    )
    assert [t.id for t in asyncio.run(rig.conversations.list_conversations(alice))] == [
        "busy"
    ]
    assert asyncio.run(rig.studies.load(bob)) is None
    assert rig.inbox.sweeps == [(NOW, timedelta(days=1))]


def test_purge_keeps_going_when_a_conversations_files_fail(clean_env):
    rig = Rig()
    rig.container.adapters.conversation_blobs.override(
        InMemoryConversationBlobs(error=UpstreamError("blob down"))
    )
    old = NOW - timedelta(days=31)
    asyncio.run(
        rig.conversations.create_conversation(rig.key(), old, conversation_id="old-a")
    )

    response = rig.call(
        "POST", "/internal/purge", headers={"authorization": f"Bearer {CRON}"}
    )

    assert response.json() == {
        "conversations": 0,
        "files_failed": 1,
        "studies": 0,
        "selfies": 0,
        "pending_searches": 0,
        "closet_files": 0,
    }
    # the rows stay, so the next run deletes the files and then the rows
    assert [
        t.id for t in asyncio.run(rig.conversations.list_conversations(rig.key()))
    ] == ["old-a"]


def test_deleting_a_conversation_whose_files_fail_keeps_it(clean_env):
    rig = Rig()
    rig.container.adapters.conversation_blobs.override(
        InMemoryConversationBlobs(error=UpstreamError("blob down"))
    )
    asyncio.run(
        rig.conversations.create_conversation(rig.key(), NOW, conversation_id="t-1")
    )

    response = rig.call("DELETE", "/v1/conversations/t-1", headers=bearer())

    assert response.status_code == 502
    assert asyncio.run(rig.conversations.get_conversation(rig.key(), "t-1")) is not None


# --- startup


@pytest.mark.parametrize(
    ("missing", "named"),
    [
        ({"database_url": None}, "DATABASE_URL"),
        ({"user_key_secret": None}, "COOLHUNTER_USER_KEY_SECRET"),
        ({"clerk_issuer": None}, "CLERK"),
        ({"clerk_authorized_parties": []}, "COOLHUNTER_CLERK_AUTHORIZED_PARTIES"),
    ],
)
def test_startup_fails_fast_naming_a_missing_setting(clean_env, missing, named):
    rig = Rig(**missing)

    with pytest.raises(RuntimeError, match=named):
        rig.call("GET", "/healthz")


def test_the_slim_app_never_builds_the_matching_pipeline(clean_env, monkeypatch):
    """Real shopper adapters (lazy, no network); every matching adapter explodes."""
    from coolhunter_api.infrastructure import (
        chat_agent,
        conversation_store,
        core_finder,
        describer,
        embedders,
        keiki,
        lazy_yolo,
        person_describer,
        quota,
        redis_stores,
        serpapi,
        thumbnails,
    )
    from redis.asyncio import Redis

    def explode(*args, **kwargs):
        raise AssertionError("the slim app reached the matching pipeline")

    for cls in (
        chat_agent.LangGraphChatAgent,
        conversation_store.SqliteConversationStore,
        core_finder.CoreGarmentFinder,
        describer.LangChainDescriber,
        embedders.CoreEmbedder,
        keiki.KeikiClient,
        lazy_yolo.LazyYolo,
        person_describer.LangChainPersonDescriber,
        quota.SqliteQuotaStore,
        redis_stores.RedisCache,
        redis_stores.RedisCropStore,
        serpapi.SerpApiSearch,
        thumbnails.HttpThumbnailFetcher,
        Redis,
    ):
        monkeypatch.setattr(cls, "__init__", explode)
    monkeypatch.setattr(Redis, "from_url", explode)
    container = ShopperContainer()
    container.platform.settings.override(settings())

    async def go():
        app = create_shopper_app(container)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://t"
            ) as client:
                health = await client.get("/healthz")
                chat = await client.post("/v1/chat", json=chat_body("hi"))
        return health, chat

    health, chat = asyncio.run(go())

    assert health.status_code == 200
    assert chat.status_code == 401
    names = set(container.adapters.providers)
    assert not names & {
        "redis_client",
        "finder",
        "shopping_search",
        "embedders",
        "quota_store",
        "keiki_client",
        "crop_store",
        "cache",
    }


def test_a_budget_turn_saves_it_to_the_users_profile(clean_env):
    budget = Intent(
        kind="profile",
        facts=StatedFacts(
            budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="EUR")
        ),
    )
    rig = Rig([budget])

    rig.chat("keep it under 80 euros")

    profile = asyncio.run(rig.profiles.load(rig.key()))
    assert profile.budget is not None


# --- catalog search, behind catalog_enabled


def _ships_to_us(rig):
    profile = Profile(country=CountryFact(code="US", confirmed_at=NOW))
    asyncio.run(rig.profiles.save(rig.key(), profile))


def test_with_the_catalog_off_find_is_coming_soon_and_never_searches(clean_env):
    rig = Rig([FIND_LINEN])
    _ships_to_us(rig)

    response = rig.chat("find me a white linen shirt")

    assert events(response)[2]["delta"] == SEARCH_SOON
    assert "data-products" not in kinds(response)
    assert rig.catalog.searches == []


def test_with_the_catalog_on_find_streams_a_products_part(clean_env):
    rig = Rig([FIND_LINEN], catalog_enabled=True)
    _ships_to_us(rig)

    response = rig.chat("find me a white linen shirt")

    assert kinds(response) == [
        "start",
        "text-start",
        "text-delta",
        "text-end",
        "data-products",
        "finish",
        "[DONE]",
    ]
    reply = events(response)[2]["delta"]
    assert "Shop X" not in reply and "123" not in reply
    part = events(response)[4]
    assert part["data"]["items"] == [{"product_id": _PID, "variant_id": f"{_PID}/v1"}]
    assert rig.catalog.searches[0][0] == "white linen shirt"
    assert rig.messages()[-1].parts[0]["type"] == "data-products"
    # the search warmed the shared cache, so the cards' lookup is a hit
    cached = rig.container.cached_catalog()
    found = asyncio.run(cached.lookup([_ref()], "US"))
    assert found[0].id == _PID
    assert rig.catalog.lookups == []


def _ref():
    from coolhunter_api.domain.catalog import ProductRef

    return ProductRef(product_id=_PID, variant_id=f"{_PID}/v1")


def test_the_container_shares_one_cached_catalog(clean_env):
    rig = Rig()
    c = rig.container

    cached = c.cached_catalog()

    assert isinstance(cached, CachedCatalog)
    assert c.cached_catalog() is cached
    assert c.find_products()._catalog is cached


# --- GET /v1/products: the cards' details, from the shared cache


_GONE_ID = "gid://shopify/p/gone-9"


def _products(rig, ids, country="US", headers=None):
    return rig.call(
        "GET",
        "/v1/products",
        params={"ids": ids, "country": country},
        headers=bearer() if headers is None else headers,
    )


def test_products_requires_auth(clean_env):
    rig = Rig(catalog_enabled=True)

    assert _products(rig, _PID, headers={}).status_code == 401
    assert rig.catalog.lookups == []


def test_products_rejects_bad_ids_and_too_many(clean_env):
    rig = Rig(catalog_enabled=True)
    too_many = ",".join(f"gid://shopify/p/t-{i}" for i in range(25))

    for ids in ("nonsense", f"{_PID},../x", too_many, f"{_PID}:"):
        assert _products(rig, ids).status_code == 422
    for country in ("us", "USA", ""):
        assert _products(rig, _PID, country=country).status_code == 422
    assert rig.catalog.lookups == []


def test_products_maps_found_and_gone_in_order(clean_env):
    known = _PAGE.products[0]
    rig = Rig(catalog_enabled=True)
    rig.catalog._known = {_PID: known}

    response = _products(rig, f"{_GONE_ID},{_PID}:{_PID}/v1,{_PID}")

    assert response.status_code == 200
    assert response.json() == {
        "products": [
            {"product_id": _GONE_ID, "variant_id": None, "gone": True},
            {
                "product_id": _PID,
                "variant_id": f"{_PID}/v1",
                "gone": False,
                "title": "Test shirt",
                "image_url": None,
                "price": "123.45",
                "currency": "USD",
                "seller": "Shop X",
                "url": "https://example.test/p",
                "available": True,
                "size": "M",
            },
            {
                "product_id": _PID,
                "variant_id": f"{_PID}/v1",
                "gone": False,
                "title": "Test shirt",
                "image_url": None,
                "price": "123.45",
                "currency": "USD",
                "seller": "Shop X",
                "url": "https://example.test/p",
                "available": True,
                "size": "M",
            },
        ]
    }


def test_products_busy_is_503(clean_env):
    from coolhunter_api.platform.errors import CatalogBusy

    rig = Rig(catalog_enabled=True)

    async def busy(refs, country):
        raise CatalogBusy("busy")

    rig.catalog.lookup = busy

    response = _products(rig, _PID)

    assert response.status_code == 503
    assert response.json()["type"] == "catalog-busy"


def test_products_404_when_disabled(clean_env):
    off = Rig()
    on = Rig(catalog_enabled=True)

    response = _products(off, _PID)

    assert response.status_code == 404
    assert response.json()["type"] == "not-found"
    assert off.catalog.lookups == []
    assert _products(on, _PID).status_code == 200


def test_products_a_variant_of_another_product_is_gone(clean_env):
    rig = Rig(catalog_enabled=True)
    other = "gid://shopify/p/test-2"
    # a catalog that wrongly answers with product 1 for a variant ref of product 2
    rig.catalog._known = {other: _PAGE.products[0]}

    response = _products(rig, f"{other}:{_PID}/v1")

    assert response.json()["products"] == [
        {"product_id": other, "variant_id": f"{_PID}/v1", "gone": True}
    ]


def test_products_a_short_lookup_marks_the_missing_gone(clean_env):
    rig = Rig(catalog_enabled=True)

    async def short(refs, country):
        return ()

    rig.catalog.lookup = short

    response = _products(rig, _PID)

    assert response.status_code == 200
    assert response.json()["products"][0]["gone"] is True


def test_products_accepts_a_real_format_variant_id(clean_env):
    rig = Rig(catalog_enabled=True)
    variant = "gid://shopify/ProductVariant/123"
    product = _PAGE.products[0].model_copy(
        update={
            "variants": (
                _PAGE.products[0].variants[0].model_copy(update={"id": variant}),
            )
        }
    )
    rig.catalog._known = {_PID: product}

    response = _products(rig, f"{_PID}:{variant}")

    assert response.status_code == 200
    assert response.json()["products"][0]["variant_id"] == variant
    assert response.json()["products"][0]["gone"] is False


def test_products_bounds_the_query_params(clean_env):
    rig = Rig(catalog_enabled=True)

    assert _products(rig, "x" * 8193).status_code == 422
    assert _products(rig, _PID, country="USA").status_code == 422


def test_search_then_products_hits_cache(clean_env):
    rig = Rig([FIND_LINEN], catalog_enabled=True)
    _ships_to_us(rig)
    rig.chat("find me a white linen shirt")

    response = _products(rig, f"{_PID}:{_PID}/v1")

    assert response.status_code == 200
    assert response.json()["products"][0]["title"] == "Test shirt"
    assert rig.catalog.lookups == []


# --- POST /v1/conversations/{id}/searches/{search_id}/pages: the next batch


_NEXT = CatalogPage(
    products=(_PAGE.products[0].model_copy(update={"id": "gid://shopify/p/test-2"}),),
    cursor="c3",
)


def _searched(**overrides):
    """A rig whose chat-1 holds one search, and that search's data part."""
    rig = Rig([FIND_LINEN], catalog_enabled=True, **overrides)
    rig.catalog._pages.append(_NEXT)
    _ships_to_us(rig)
    response = rig.chat("find me a white linen shirt")
    [part] = [
        e for e in events(response) if e != "[DONE]" and e["type"] == "data-products"
    ]
    return rig, part["data"]


def _page(rig, search_id, body, conversation="chat-1", sub=OWNER):
    return rig.call(
        "POST",
        f"/v1/conversations/{conversation}/searches/{search_id}/pages",
        json=body,
        headers=bearer(sub),
    )


class _Logs:
    def __init__(self):
        self.entries = []

    def info(self, event, **fields):
        self.entries.append({"event": event, **fields})

    def warning(self, event, **fields):
        self.entries.append({"event": event, **fields})


def test_a_page_continues_the_recorded_search_without_the_model(clean_env, monkeypatch):
    from coolhunter_api.entrypoints import shopper_api

    rig, data = _searched()
    before = rig.messages()
    routed = len(rig.router.calls)
    log = _Logs()
    monkeypatch.setattr(shopper_api, "_log", log)

    response = _page(rig, data["search_id"], {"cursor": data["cursor"]})
    logs = log.entries

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "matches", "next_cursor"}
    assert body["items"] == [
        {"product_id": "gid://shopify/p/test-2", "variant_id": f"{_PID}/v1"}
    ]
    assert body["matches"] == [{"reasons": []}]
    assert body["next_cursor"] == "c3"
    # the recorded query and filters, the cursor given, one provider call
    first, second = rig.catalog.searches
    assert second == (first[0], first[1], "c2")
    # nothing written, no model asked
    assert rig.messages() == before
    assert len(rig.router.calls) == routed
    # telemetry: count, duration and outcome only
    [entry] = [e for e in logs if e["event"] == "search_page"]
    assert set(entry) == {"event", "outcome", "count", "latency_ms"}
    assert entry["outcome"] == "page" and entry["count"] == 1


def test_a_later_batch_takes_the_cursor_the_provider_returned(clean_env):
    rig, data = _searched()

    response = _page(rig, data["search_id"], {"cursor": "c3"})

    assert response.status_code == 200
    assert rig.catalog.searches[-1][2] == "c3"


def test_another_users_search_reads_as_not_found(clean_env):
    rig, data = _searched()

    response = _page(rig, data["search_id"], {"cursor": "c2"}, sub=OTHER_OWNER)

    assert is_problem(response, 404, "conversation-not-found")
    assert len(rig.catalog.searches) == 1


def test_an_unknown_search_or_conversation_is_404(clean_env):
    rig, data = _searched()

    assert is_problem(_page(rig, "0" * 32, {"cursor": "c2"}), 404, "search-not-found")
    assert is_problem(_page(rig, "a.b", {"cursor": "c2"}), 404, "search-not-found")
    assert is_problem(
        _page(rig, data["search_id"], {"cursor": "c2"}, conversation="chat-9"),
        404,
        "conversation-not-found",
    )
    rig.call("DELETE", "/v1/conversations/chat-1", headers=bearer())
    assert is_problem(
        _page(rig, data["search_id"], {"cursor": "c2"}), 404, "conversation-not-found"
    )
    assert len(rig.catalog.searches) == 1


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"cursor": ""},
        {"cursor": 7},
        {"cursor": None},
        {"cursor": "x" * 2049},
        {"cursor": "a\nb"},
        {"cursor": "c2", "query": "anything else"},
        {"cursor": "c2", "filters": {"country": "GB"}},
        ["c2"],
    ],
)
def test_a_malformed_cursor_or_an_injected_criterion_is_422(clean_env, body):
    rig, data = _searched()

    response = _page(rig, data["search_id"], body)

    assert is_problem(response, 422, "invalid-request")
    assert len(rig.catalog.searches) == 1


def test_pages_are_404_while_the_catalog_is_off(clean_env):
    rig = Rig()

    response = _page(rig, "0" * 32, {"cursor": "c2"})

    assert is_problem(response, 404, "not-found")
    assert rig.catalog.searches == []


def test_a_busy_or_down_provider_is_its_problem(clean_env):
    from coolhunter_api.platform.errors import CatalogBusy

    rig, data = _searched()

    async def busy(query, filters, cursor=None):
        raise CatalogBusy("busy")

    rig.catalog.search = busy
    assert is_problem(
        _page(rig, data["search_id"], {"cursor": "c2"}), 503, "catalog-busy"
    )

    async def down(query, filters, cursor=None):
        raise UpstreamError("down")

    rig.catalog.search = down
    assert is_problem(
        _page(rig, data["search_id"], {"cursor": "c2"}), 502, "upstream-error"
    )


def test_an_expired_cursor_is_a_stale_page_with_a_restart_action(clean_env):
    rig, data = _searched()
    calls = []

    async def expiring(query, filters, cursor=None):
        calls.append(cursor)
        if cursor is not None:
            raise UpstreamError("expired")
        return _PAGE

    rig.catalog.search = expiring

    response = _page(rig, data["search_id"], {"cursor": "c2"})

    assert is_problem(response, 409, "stale-page")
    body = response.json()
    assert body["action"] == "restart"
    # the restarted first batch, shaped as a page, replaces the client's pages
    assert body["restart"] == {
        "items": [{"product_id": _PID, "variant_id": f"{_PID}/v1"}],
        "matches": [{"reasons": []}],
        "next_cursor": "c2",
    }
    assert calls == ["c2", None]


def test_a_search_id_under_another_of_the_users_conversations_is_404(clean_env):
    rig, data = _searched()
    rig.call("POST", "/v1/conversations", json={"id": "chat-2"}, headers=bearer())

    response = _page(rig, data["search_id"], {"cursor": "c2"}, conversation="chat-2")

    assert is_problem(response, 404, "search-not-found")
    assert len(rig.catalog.searches) == 1


def test_the_end_of_a_search_is_an_empty_page(clean_env):
    rig, data = _searched()
    rig.catalog._pages = []

    response = _page(rig, data["search_id"], {"cursor": "c2"})

    assert response.status_code == 200
    assert response.json() == {"items": [], "matches": [], "next_cursor": None}


def test_history_serves_a_part_stored_without_a_search_id_as_stored(clean_env):
    rig, data = _searched()
    old = {
        "type": "data-products",
        "data": {
            "query": "old coat",
            "filters": {"country": "US"},
            "cursor": "old-2",
            "items": [],
        },
    }
    asyncio.run(
        rig.conversations.append_message(
            rig.key(),
            "chat-1",
            ConversationMessage(
                id="old-1",
                role="assistant",
                text="Earlier results.",
                parts=(old,),
                created_at=NOW,
            ),
        )
    )

    messages = rig.call(
        "GET", "/v1/conversations/chat-1/messages", headers=bearer()
    ).json()["messages"]

    assert messages[1]["parts"][1]["data"] == data
    # served exactly as stored: no invented search id, so nothing pages it
    assert messages[2]["parts"][1] == old
    assert rig.messages()[-1].parts[0] == old
    response = _page(rig, "old-1.1", {"cursor": "old-2"})
    assert response.status_code == 404
    assert all(search[0] != "old coat" for search in rig.catalog.searches)


# --- /v1/profile


@pytest.mark.parametrize("method", ["GET", "PATCH", "DELETE"])
def test_profile_requires_auth(clean_env, method):
    response = Rig().call(method, "/v1/profile", json={} if method == "PATCH" else None)

    assert is_problem(response, 401, "unauthorized")


def test_a_new_user_gets_an_empty_profile_that_needs_onboarding(clean_env):
    response = Rig().call("GET", "/v1/profile", headers=bearer())

    body = response.json()
    assert response.status_code == 200
    assert body["gender"] is None
    assert body["sizes"] == []
    assert body["onboarding"]["needed"] is True
    assert body["onboarding"]["onboarded"] is None


def test_the_first_get_records_when_the_user_joined(clean_env):
    rig = Rig()

    first = rig.call("GET", "/v1/profile", headers=bearer()).json()
    rig.clock.advance(86400)
    second = rig.call("GET", "/v1/profile", headers=bearer()).json()

    assert first["joined_at"] is not None
    assert second["joined_at"] == first["joined_at"]
    assert asyncio.run(rig.profiles.load(rig.key())).joined_at == NOW


def test_patch_onboarded_skipped_stops_onboarding_and_survives_a_second_patch(
    clean_env,
):
    rig = Rig()

    first = rig.call(
        "PATCH", "/v1/profile", json={"onboarded": "skipped"}, headers=bearer()
    )
    second = rig.call(
        "PATCH", "/v1/profile", json={"onboarded": "completed"}, headers=bearer()
    )

    assert first.status_code == 200
    assert first.json()["onboarding"]["needed"] is False
    assert first.json()["onboarding"]["onboarded"]["outcome"] == "skipped"
    assert second.json()["onboarding"]["onboarded"]["outcome"] == "skipped"


def test_patch_saves_gender_and_sizes_and_the_agent_sees_them(clean_env):
    rig = Rig()
    change = {
        "gender": "female",
        "sizes": [{"garment_class": "top", "notation": "letter", "value": "M"}],
    }

    response = rig.call("PATCH", "/v1/profile", json=change, headers=bearer())

    stored = asyncio.run(rig.profiles.load(rig.key()))
    assert response.status_code == 200
    assert response.json()["gender"] == "female"
    assert response.json()["sizes"][0]["value"] == "M"
    assert stored.gender is not None
    assert stored.sizes[0].value == "M"


def test_the_profile_has_no_clothing_preferences_any_more(clean_env):
    rig = Rig()

    sent = rig.call(
        "PATCH",
        "/v1/profile",
        json={"clothing_preferences": {"set_department": "womens"}},
        headers=bearer(),
    )
    read = rig.call("GET", "/v1/profile", headers=bearer())

    assert sent.status_code == 422
    assert "clothing_preferences" not in read.json()


def test_chat_facts_show_in_the_profile(clean_env):
    rig = Rig([SIZE_M])
    rig.chat()

    body = rig.call("GET", "/v1/profile", headers=bearer()).json()

    assert [s["value"] for s in body["sizes"]] == ["M"]


def test_patch_with_an_unknown_field_is_refused(clean_env):
    response = Rig().call("PATCH", "/v1/profile", json={"shoe": 42}, headers=bearer())

    assert is_problem(response, 422, "invalid-request")


def test_patch_with_a_bad_currency_is_refused(clean_env):
    response = Rig().call(
        "PATCH", "/v1/profile", json={"currency": "dollars"}, headers=bearer()
    )

    assert is_problem(response, 422, "invalid-profile")


def test_one_users_profile_is_not_another_users(clean_env):
    rig = Rig()
    rig.call("PATCH", "/v1/profile", json={"gender": "male"}, headers=bearer(OWNER))

    bob = rig.call("GET", "/v1/profile", headers=bearer(OTHER_OWNER)).json()

    assert bob["gender"] is None
    assert bob["onboarding"]["needed"] is True


def test_delete_forgets_the_profile_and_conversations(clean_env):
    rig = Rig([SIZE_M])
    rig.chat()
    rig.call("PATCH", "/v1/profile", json={"onboarded": "skipped"}, headers=bearer())
    asyncio.run(
        rig.studies.save(rig.key(), ColourStudy(step="awaiting_selfie", updated_at=NOW))
    )

    deleted = rig.call("DELETE", "/v1/profile", headers=bearer())
    after = rig.call("GET", "/v1/profile", headers=bearer()).json()

    assert deleted.status_code == 204
    assert deleted.content == b""
    assert asyncio.run(rig.studies.load(rig.key())) is None
    assert rig.call("GET", "/v1/conversations", headers=bearer()).json() == {
        "conversations": []
    }
    assert rig.inbox.deleted_owners == [OWNER]
    assert after["sizes"] == []
    assert after["onboarding"]["needed"] is True


# --- /v1/profile/colour-study

STUDY = "/v1/profile/colour-study"


def _study_call(rig, method, suffix="", **kwargs):
    return rig.call(method, STUDY + suffix, headers=bearer(), **kwargs)


def test_the_study_runs_start_selfie_answers_confirm_and_saves_the_season(clean_env):
    rig = Rig()

    async def scenario(client):
        h = bearer()
        return [
            await client.post(STUDY, headers=h),
            await client.post(STUDY + "/selfie", json={"pathname": SELFIE}, headers=h),
            await client.post(
                STUDY + "/answers",
                json={"jewellery": "gold", "tan": "tans"},
                headers=h,
            ),
            await client.post(STUDY + "/confirm", headers=h),
            await client.get(STUDY, headers=h),
        ]

    started, selfie, answered, confirmed, after = rig.run(scenario)

    assert started.json()["step"] == "awaiting_selfie"
    assert selfie.json()["step"] == "q_jewellery"
    assert answered.json()["step"] == "playback"
    season = answered.json()["season"]
    assert season is not None and answered.json()["palette"]
    assert confirmed.status_code == 200
    assert confirmed.json()["step"] == "confirmed"
    assert confirmed.json()["confirmed"] is True
    assert after.json()["step"] is None
    saved = asyncio.run(rig.profiles.load(rig.key()))
    assert saved.colour.season == season
    assert rig.inbox.takes == [(SELFIE, OWNER)]


@pytest.mark.parametrize(
    "error,status,slug",
    [
        (TooDark("dark"), 422, "too-dark"),
        (NoFaceFound("none"), 422, "no-face-found"),
        (InvalidPhoto("bad"), 422, "invalid-photo"),
        (PhotoTooLarge("big"), 413, "photo-too-large"),
    ],
)
def test_an_unreadable_selfie_is_its_problem_and_the_study_awaits_another(
    clean_env, error, status, slug
):
    rig = Rig(analyser=FakeFaceAnalyser(error=error))

    response = _study_call(rig, "POST", "/selfie", json={"pathname": SELFIE})

    assert is_problem(response, status, slug)
    assert rig.inbox.deleted == [SELFIE]
    assert _study_call(rig, "GET").json()["step"] == "awaiting_selfie"


def test_a_selfie_of_another_user_is_refused_and_not_deleted(clean_env):
    rig = Rig()
    theirs = f"selfies/{OTHER_OWNER}/x.jpg"
    rig.inbox.put(theirs)

    response = _study_call(rig, "POST", "/selfie", json={"pathname": theirs})

    assert is_problem(response, 422, "invalid-photo")
    assert theirs in rig.inbox.stored
    assert rig.inbox.deleted == []
    assert rig.analyser.calls == []
    assert _study_call(rig, "GET").json()["step"] == "awaiting_selfie"


def _colour(rig):
    return asyncio.run(rig.profiles.load(rig.key())).colour


def test_confirm_without_a_study_is_409_study_not_ready(clean_env):
    rig = Rig()

    response = _study_call(rig, "POST", "/confirm")

    assert is_problem(response, 409, "study-not-ready")
    assert _colour(rig) is None


def test_confirm_before_the_selfie_or_the_answers_is_409(clean_env):
    rig = Rig()
    _study_call(rig, "POST")
    awaiting = _study_call(rig, "POST", "/confirm")
    _study_call(rig, "POST", "/selfie", json={"pathname": SELFIE})
    asked = _study_call(rig, "POST", "/confirm")

    assert is_problem(awaiting, 409, "study-not-ready")
    assert is_problem(asked, 409, "study-not-ready")
    assert _colour(rig) is None
    assert _study_call(rig, "GET").json()["step"] == "q_jewellery"


def test_confirm_after_the_answers_saves_the_season_and_a_second_confirm_is_409(
    clean_env,
):
    rig = Rig()
    _study_call(rig, "POST", "/selfie", json={"pathname": SELFIE})
    answered = _study_call(
        rig, "POST", "/answers", json={"jewellery": "gold", "tan": "tans"}
    )

    first = _study_call(rig, "POST", "/confirm")
    saved = _colour(rig)
    second = _study_call(rig, "POST", "/confirm")

    assert first.status_code == 200
    assert saved.season == answered.json()["season"]
    assert is_problem(second, 409, "study-not-ready")
    assert _colour(rig) == saved


def test_answers_before_a_selfie_are_409_study_not_ready(clean_env):
    rig = Rig()
    _study_call(rig, "POST")

    response = _study_call(
        rig, "POST", "/answers", json={"jewellery": "gold", "tan": "tans"}
    )

    assert is_problem(response, 409, "study-not-ready")


def test_starting_again_replaces_the_study_in_progress(clean_env):
    rig = Rig()
    _study_call(rig, "POST", "/selfie", json={"pathname": SELFIE})

    restarted = _study_call(rig, "POST")

    assert restarted.json()["step"] == "awaiting_selfie"
    assert _study_call(rig, "GET").json()["step"] == "awaiting_selfie"


def test_an_oversized_selfie_pathname_is_422_invalid_request(clean_env):
    response = _study_call(
        Rig(), "POST", "/selfie", json={"pathname": f"selfies/{OWNER}/" + "x" * 300}
    )

    assert is_problem(response, 422, "invalid-request")


def test_a_study_the_user_discards_leaves_the_season(clean_env):
    rig = Rig()
    _study_call(rig, "POST")
    _study_call(rig, "POST", "/selfie", json={"pathname": SELFIE})
    _study_call(rig, "POST", "/answers", json={"jewellery": "gold", "tan": "tans"})
    _study_call(rig, "POST", "/confirm")
    season = asyncio.run(rig.profiles.load(rig.key())).colour.season
    _study_call(rig, "POST")

    response = _study_call(rig, "DELETE")

    assert response.status_code == 204
    assert _study_call(rig, "GET").json()["step"] is None
    assert asyncio.run(rig.profiles.load(rig.key())).colour.season == season


@pytest.mark.parametrize(
    "body",
    [
        {"jewellery": "platinum", "tan": "tans"},
        {"jewellery": "gold", "tan": "tans", "extra": 1},
        {"jewellery": "gold"},
    ],
)
def test_answers_with_an_unknown_value_are_refused(clean_env, body):
    response = _study_call(Rig(), "POST", "/answers", json=body)

    assert is_problem(response, 422, "invalid-request")


@pytest.mark.parametrize(
    "method,suffix",
    [
        ("GET", ""),
        ("POST", ""),
        ("POST", "/selfie"),
        ("POST", "/answers"),
        ("POST", "/confirm"),
        ("DELETE", ""),
    ],
)
def test_the_colour_study_requires_auth(clean_env, method, suffix):
    response = Rig().call(method, STUDY + suffix)

    assert is_problem(response, 401, "unauthorized")


# --- /v1/profile/style-quiz

QUIZ_PATH = "/v1/profile/style-quiz"
_REQUIRED_QUESTIONS = ("appearance", "outfit", "silhouette", "details")


def _quiz_answers(slug="classic"):
    return [
        {"question_id": q, "option_ids": [f"{q}.{slug}"]} for q in _REQUIRED_QUESTIONS
    ]


@pytest.mark.parametrize(
    "method,suffix",
    [("GET", ""), ("POST", "/preview"), ("PUT", ""), ("DELETE", "")],
)
def test_style_quiz_routes_need_a_sign_in(clean_env, method, suffix):
    body = {"answers": _quiz_answers()} if method in ("POST", "PUT") else None

    response = Rig().call(method, QUIZ_PATH + suffix, json=body)

    assert is_problem(response, 401, "unauthorized")


def test_get_returns_the_definition(clean_env):
    response = Rig().call("GET", QUIZ_PATH, headers=bearer())

    body = response.json()
    assert response.status_code == 200
    assert [q["id"] for q in body["questions"]][:4] == list(_REQUIRED_QUESTIONS)


def test_preview_returns_scores_and_saves_nothing(clean_env):
    rig = Rig()

    response = rig.call(
        "POST",
        QUIZ_PATH + "/preview",
        json={"answers": _quiz_answers()},
        headers=bearer(),
    )

    assert response.status_code == 200
    assert response.json()["affinities"]
    assert asyncio.run(rig.profiles.load(rig.key())).personal_style is None


def test_put_saves_and_the_profile_then_shows_it(clean_env):
    rig = Rig()

    put = rig.call(
        "PUT", QUIZ_PATH, json={"answers": _quiz_answers()}, headers=bearer()
    )
    profile = rig.call("GET", "/v1/profile", headers=bearer()).json()

    assert put.status_code == 200
    assert profile["personal_style"] == put.json()
    assert asyncio.run(rig.profiles.load(rig.key())).personal_style is not None


def test_put_with_an_unknown_option_is_a_422_problem_and_saves_nothing(clean_env):
    rig = Rig()
    answers = _quiz_answers()
    answers[0]["option_ids"] = ["appearance.nonsense"]

    response = rig.call("PUT", QUIZ_PATH, json={"answers": answers}, headers=bearer())

    assert is_problem(response, 422, "invalid-style-quiz")
    assert asyncio.run(rig.profiles.load(rig.key())).personal_style is None


def test_put_with_nine_answers_is_rejected(clean_env):
    answers = _quiz_answers() + [
        {"question_id": f"q{i}", "option_ids": []} for i in range(5)
    ]

    response = Rig().call("PUT", QUIZ_PATH, json={"answers": answers}, headers=bearer())

    assert is_problem(response, 422, "invalid-request")


def test_delete_clears_and_is_204(clean_env):
    rig = Rig()
    rig.call("PUT", QUIZ_PATH, json={"answers": _quiz_answers()}, headers=bearer())

    response = rig.call("DELETE", QUIZ_PATH, headers=bearer())

    assert response.status_code == 204
    assert asyncio.run(rig.profiles.load(rig.key())).personal_style is None


def test_another_users_style_is_not_visible(clean_env):
    rig = Rig()
    rig.call("PUT", QUIZ_PATH, json={"answers": _quiz_answers()}, headers=bearer())

    other = rig.call("GET", "/v1/profile", headers=bearer(OTHER_OWNER)).json()

    assert other["personal_style"] is None
    assert asyncio.run(rig.profiles.load(rig.key())).personal_style is not None


FRAGRANCE_PATH = "/v1/profile/fragrance-quiz"


def _fragrance_answers(**updates):
    return {
        "version": 1,
        "notes": ["citrus"],
        "moods": ["unsure"],
        "impressions": ["unsure"],
        "occasions": ["unsure"],
        "projection": "unsure",
        "avoids": ["no-fragrance"],
    } | updates


@pytest.mark.parametrize(
    "method,suffix",
    [
        ("GET", ""),
        ("GET", "/favorites?q=wood"),
        ("POST", "/preview"),
        ("PUT", ""),
        ("DELETE", ""),
    ],
)
def test_fragrance_routes_require_sign_in(clean_env, method, suffix):
    response = Rig().call(method, FRAGRANCE_PATH + suffix, json=_fragrance_answers())
    assert is_problem(response, 401, "unauthorized")


def test_fragrance_definition_preview_confirm_and_clear(clean_env):
    rig = Rig()
    get = rig.call("GET", FRAGRANCE_PATH, headers=bearer())
    assert get.status_code == 200
    assert get.json()["version"] == 1
    assert len(get.json()["questions"]) == 7
    preview = rig.call(
        "POST", FRAGRANCE_PATH + "/preview", json=_fragrance_answers(), headers=bearer()
    )
    assert preview.status_code == 200
    assert preview.json()["preferences"]["title"] == "Fragrance-free"
    assert asyncio.run(rig.profiles.load(rig.key())).fragrance is None
    assert preview.json()["matches"] == []
    put = rig.call("PUT", FRAGRANCE_PATH, json=_fragrance_answers(), headers=bearer())
    assert put.status_code == 200
    assert (
        rig.call("GET", "/v1/profile", headers=bearer()).json()["fragrance"]
        == put.json()
    )
    assert (
        rig.call("GET", "/v1/profile", headers=bearer(OTHER_OWNER)).json()["fragrance"]
        is None
    )
    assert rig.call("DELETE", FRAGRANCE_PATH, headers=bearer()).status_code == 204
    assert asyncio.run(rig.profiles.load(rig.key())).fragrance is None


@pytest.mark.parametrize("query", ["x", "x" * 121])
def test_fragrance_favorite_query_bounds(clean_env, query):
    response = Rig().call(
        "GET", FRAGRANCE_PATH + "/favorites", params={"q": query}, headers=bearer()
    )
    assert is_problem(response, 422, "invalid-request")


def test_fragrance_invalid_answers_rejected(clean_env):
    rig = Rig()
    response = rig.call(
        "PUT",
        FRAGRANCE_PATH,
        json=_fragrance_answers(notes=["invalid"]),
        headers=bearer(),
    )
    assert is_problem(response, 422, "invalid-fragrance-quiz")
    assert asyncio.run(rig.profiles.load(rig.key())).is_empty


def test_fragrance_catalog_search_and_outage(clean_env):
    rig = Rig()
    found = rig.call(
        "GET", FRAGRANCE_PATH + "/favorites", params={"q": "Rose"}, headers=bearer()
    )
    assert found.status_code == 200
    assert found.json()[0]["id"] == "rose-edp"
    assert found.json()[0]["concentration"] == "EDP"
    assert asyncio.run(rig.profiles.load(rig.key())).is_empty
    rig.fragrance_catalog.unavailable = True
    preview = rig.call(
        "POST",
        FRAGRANCE_PATH + "/preview",
        json=_fragrance_answers(avoids=[]),
        headers=bearer(),
    )
    assert preview.status_code == 200
    assert preview.json()["availability"] == "unavailable"
    confirm = rig.call(
        "PUT", FRAGRANCE_PATH, json=_fragrance_answers(avoids=[]), headers=bearer()
    )
    assert confirm.status_code == 200


def test_fragrance_oversized_answers_rejected_before_catalog(clean_env):
    rig = Rig()
    response = rig.call(
        "POST",
        FRAGRANCE_PATH + "/preview",
        json=_fragrance_answers(notes=["citrus", "green", "water", "woods"]),
        headers=bearer(),
    )
    assert is_problem(response, 422, "invalid-request")
    assert rig.fragrance_catalog.calls == []


@pytest.mark.parametrize(
    "method,suffix", [("POST", "/preview"), ("PUT", "")], ids=["preview", "confirm"]
)
@pytest.mark.parametrize("fault", ["wrong-version", "missing-field", "string-version"])
def test_fragrance_malformed_answers_422_without_catalog_or_save(
    clean_env, method, suffix, fault
):
    rig = Rig()
    body = _fragrance_answers(
        avoids=[], favourites=[{"provider_id": "rose-edp", "label": "Rose"}]
    )
    if fault == "wrong-version":
        body["version"] = 2
    elif fault == "string-version":
        body["version"] = "1"
    else:
        del body["projection"]
    response = rig.call(method, FRAGRANCE_PATH + suffix, json=body, headers=bearer())
    assert response.status_code == 422
    assert rig.fragrance_catalog.calls == []
    assert asyncio.run(rig.profiles.load(rig.key())).is_empty
    assert rig.profiles.saves == []


SCENTS_PATH = "/v1/profile/scents"


def _scents_body(**updates):
    return {
        "liked": [{"note": "Rose", "scent_class": "floral", "guessed": False}],
        "avoided": [{"note": "oud"}],
    } | updates


def test_scents_routes_replace_read_and_clear(clean_env):
    rig = Rig()
    assert rig.call("GET", "/v1/profile", headers=bearer()).json()["scents"] is None
    put = rig.call("PUT", SCENTS_PATH, json=_scents_body(), headers=bearer())
    assert put.status_code == 200
    assert put.json()["liked"] == [
        {"note": "rose", "scent_class": "floral", "guessed": False}
    ]
    assert set(put.json()) == {"liked", "avoided", "confirmed_at"}
    read = rig.call("GET", "/v1/profile", headers=bearer()).json()["scents"]
    assert read == put.json()
    again = rig.call(
        "PUT", SCENTS_PATH, json={"liked": [], "avoided": []}, headers=bearer()
    )
    assert again.status_code == 200 and again.json() is None
    rig.call("PUT", SCENTS_PATH, json=_scents_body(), headers=bearer())
    assert rig.call("DELETE", SCENTS_PATH, headers=bearer()).status_code == 204
    assert asyncio.run(rig.profiles.load(rig.key())).scents is None


@pytest.mark.parametrize(
    "body",
    [
        {"liked": [{"note": "oud"}], "avoided": [{"note": "OUD"}]},
        {"liked": [{"note": "rose"}, {"note": "rose"}], "avoided": []},
        {"liked": [{"note": f"n{i}"} for i in range(9)], "avoided": []},
        {"liked": [{"note": "x" * 61}], "avoided": []},
        {"liked": [{"note": "rose", "scent_class": "nope"}], "avoided": []},
        {"liked": [{"note": "rose", "guessed": True}], "avoided": []},
    ],
)
def test_scents_put_rejects_a_violation(clean_env, body):
    rig = Rig()
    response = rig.call("PUT", SCENTS_PATH, json=body, headers=bearer())
    assert is_problem(response, 422, "invalid-request")
    assert asyncio.run(rig.profiles.load(rig.key())).scents is None


def test_scents_put_is_refused_while_the_quiz_is_saved(clean_env):
    rig = Rig()
    rig.call("PUT", FRAGRANCE_PATH, json=_fragrance_answers(), headers=bearer())
    response = rig.call("PUT", SCENTS_PATH, json=_scents_body(), headers=bearer())
    assert is_problem(response, 409, "scents-conflict")
    assert asyncio.run(rig.profiles.load(rig.key())).scents is None


def test_scents_routes_require_sign_in(clean_env):
    assert is_problem(
        Rig().call("PUT", SCENTS_PATH, json=_scents_body()), 401, "unauthorized"
    )
    assert is_problem(Rig().call("DELETE", SCENTS_PATH), 401, "unauthorized")


def test_the_quiz_routes_clear_and_replace_the_scents(clean_env):
    rig = Rig()
    rig.call("PUT", SCENTS_PATH, json=_scents_body(), headers=bearer())
    rig.call("PUT", FRAGRANCE_PATH, json=_fragrance_answers(), headers=bearer())
    stored = asyncio.run(rig.profiles.load(rig.key()))
    assert stored.fragrance is not None and stored.scents is None
    asyncio.run(rig.profiles.mutate(rig.key(), lambda p: p.forget("fragrance")))
    rig.call("PUT", SCENTS_PATH, json=_scents_body(), headers=bearer())
    assert rig.call("DELETE", FRAGRANCE_PATH, headers=bearer()).status_code == 204
    assert asyncio.run(rig.profiles.load(rig.key())).scents is None


def _fragrances(rig, ids, headers=None):
    return rig.call(
        "GET",
        "/v1/fragrances",
        params={"ids": ids},
        headers=bearer() if headers is None else headers,
    )


def _tenml_rig(**overrides) -> Rig:
    rig = Rig(fragrance_tools_enabled=True, **overrides)
    profile = FragranceProfile(
        id="p1",
        house="Maison",
        name="Nuit",
        key_notes=("rose",),
        character="a hushed smoky room",
        source_url="https://10ml.com/p/nuit",
    )
    rig.discovery = FakeFragranceDiscovery(
        lookups={"p1": FragranceLookup(status="found", profile=profile)}
    )
    rig.container.adapters.fragrance_discovery.override(rig.discovery)
    return rig


def test_fragrances_requires_auth(clean_env):
    rig = _tenml_rig()

    assert _fragrances(rig, "p1", headers={}).status_code == 401
    assert rig.discovery.calls == []


def test_fragrances_404_when_the_tools_are_off(clean_env):
    response = _fragrances(Rig(), "p1")

    assert response.status_code == 404
    assert response.json()["type"] == "not-found"


def test_fragrances_returns_details_without_provider_prose(clean_env):
    response = _fragrances(_tenml_rig(), "p1,gone")

    assert response.status_code == 200
    [one] = response.json()["fragrances"]
    assert one["id"] == "p1"
    assert one["notes"] == ["rose"]
    assert one["url"] == "https://10ml.com/p/nuit"
    assert "smoky" not in response.text
    assert not {"character", "differences", "closeness"} & set(one)


def test_fragrances_rejects_bad_and_too_many_ids(clean_env):
    rig = _tenml_rig()
    seven = ",".join(f"p{i}" for i in range(7))

    for ids in ("../x", "a b", "p1,", "p1\n", "x" * 121, seven):
        assert _fragrances(rig, ids).status_code == 422
    assert _fragrances(rig, "").status_code == 422
    assert rig.discovery.calls == []


def test_fragrances_accepts_a_long_slug_id(clean_env):
    assert _fragrances(_tenml_rig(), "x" * 100).status_code == 200
