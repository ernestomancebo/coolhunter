"""TurnProcessor with chat enabled: photo and text turns answered by the chat agent."""

import asyncio
import io
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import structlog.testing
from coolhunter_api.application.chat_tools import ChatTools
from coolhunter_api.application.conversation_key import conversation_key
from coolhunter_api.application.conversation_rows import rows_from_report
from coolhunter_api.application.ports import AgentReply
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Association, Garment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import GarmentResult, Match, MatchReport, Versions
from coolhunter_api.domain.photo import Box
from coolhunter_api.entrypoints.keiki_reply import ACK, FAILURES, HELP, format_result
from coolhunter_api.entrypoints.keiki_turn import ChatWiring, KeikiTurn, TurnProcessor
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.infrastructure.keiki import KeikiClient
from coolhunter_api.platform.errors import ChatFailed, UpstreamError
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    FakeClock,
    FakeShoppingSearch,
    InMemoryCache,
    InMemoryConversationStore,
    InMemoryQuotaStore,
    ScriptedChatAgent,
)
from fakeredis import FakeAsyncRedis
from PIL import Image

TURN_URL = "https://onkeiki.com/api/turns/t1"
FIRST_URL = "https://onkeiki.com/files/a.png?sig=placeholder-sig"
SECOND_URL = "https://onkeiki.com/files/b.png?sig=placeholder-sig"
TOKEN = "placeholder-token"
CONVERSATION = "placeholder-conversation"
SECRET = "placeholder-signing-secret"
KEY = conversation_key(CONVERSATION, SECRET)
T0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
WIDE = [20, 30, 45, 60, 80, 110, 150, 210]
PERSON_TEXT = "placeholder person words"


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def match(rank, price):
    return Match(
        listing=Listing(
            title=f"Coat L{rank}",
            price=Decimal(price),
            currency="USD",
            merchant="Shop",
            thumbnail_url="https://t.example/x",
            link=f"https://shop.example/coat/{rank}",
            position=rank,
        ),
        score=1 / rank,
        rank=rank,
    )


def report():
    ranked = tuple(match(r, p) for r, p in enumerate(WIDE, start=1))
    garment = Garment(
        id="g1",
        class_name="outer",
        score=0.9,
        box=Box(x1=0, y1=0, x2=1, y2=1),
        polygon=(),
        region="upper",
        association=Association(status="unknown", person=None, share=0.0, reason="x"),
    )
    return MatchReport(
        people=(),
        unassigned=(
            GarmentResult(
                garment=garment,
                description=Description(text="red coat"),
                matches=ranked[:3],
                ranked=ranked,
            ),
        ),
        notes=(),
        versions=Versions(
            segmenter="s", embedders=(), vlm_model="v", search_engine="e"
        ),
    )


class FakeClient(KeikiClient):
    def __init__(self, fail_send_at=(), on_chat=None):
        super().__init__(None, ("onkeiki.com",))
        self.sent = []
        self.completed = []
        self.downloads = []
        self.fail_send_at = set(fail_send_at)
        self.on_chat = on_chat

    async def download(self, url, max_bytes):
        self.downloads.append(url)
        return png()

    async def send_message(self, turn_url, token, text, key):
        index = len(self.sent)
        self.sent.append((text, key))
        if self.on_chat is not None and key.endswith(":chat"):
            await self.on_chat()
        if index in self.fail_send_at:
            raise RuntimeError("send failed")

    async def complete(self, turn_url, token, status, error=None):
        self.completed.append((status, error))


def image(url=FIRST_URL, mime="image/png"):
    return {"id": "a", "mimeType": mime, "size": 1, "url": url}


def turn(attachments=(), texts=(PERSON_TEXT,), turn_id="t1"):
    messages = [{"text": t, "attachments": []} for t in texts]
    if attachments:
        messages.append({"attachments": list(attachments)})
    return KeikiTurn.model_validate(
        {
            "turnId": turn_id,
            "conversationId": CONVERSATION,
            "keiki": {"turnUrl": TURN_URL},
            "messages": messages,
        }
    )


class Env:
    def __init__(
        self, agent=None, chat_enabled=True, analyse=None, client=None, **over
    ):
        self.client = client or FakeClient()
        self.store = InMemoryConversationStore()
        self.agent = agent or ScriptedChatAgent(
            [AgentReply(text="Here is what I found.", listing_ids=("1-1", "1-2"))]
        )
        self.clock = FakeClock(T0)
        self.quota = InMemoryQuotaStore()
        self.analysed = []
        self.graph_runs = []
        self.tools_built = []

        async def default_analyse(photo):
            self.analysed.append(photo)
            return report()

        async def graph_runner(photo):
            self.graph_runs.append(photo)
            return MatchResponse.from_report(report())

        def tools(key):
            search = SearchListings(
                FakeShoppingSearch(default=()),
                InMemoryCache(self.clock),
                "us",
                "en",
                3600,
                quota=self.quota,
                clock=self.clock,
                monthly_cap=10,
            )
            built = ChatTools(
                self.store, key, search, self.quota, self.clock, 10, max_searches=2
            )
            self.tools_built.append(built)
            return built

        base = {
            "keiki_conversation_id": CONVERSATION,
            "keiki_turn_timeout_seconds": 5,
            "keiki_signing_secret": SECRET,
            "chat_enabled": chat_enabled,
        }
        self.settings = Settings(_env_file=None, **(base | over))
        self.proc = TurnProcessor(
            self.client,
            graph_runner,
            FakeAsyncRedis(),
            self.settings,
            chat=ChatWiring(
                store=self.store,
                agent=self.agent,
                tools=tools,
                analyse=analyse or default_analyse,
                clock=self.clock,
            ),
        )

    def process(self, t):
        asyncio.run(self.proc.process(t, TOKEN))

    def state(self):
        return asyncio.run(self.store.load(KEY))

    def seed(self):
        asyncio.run(self.aseed())

    async def aseed(self):
        garments, listings = rows_from_report(report())
        await self.store.start_session(KEY, garments, listings, T0)


FALLBACK = format_result(MatchResponse.from_report(report()))


# --- the message model -------------------------------------------------------


def test_message_text_is_tolerant_and_joined():
    t = KeikiTurn.model_validate(
        {
            "turnId": "t1",
            "conversationId": CONVERSATION,
            "keiki": {"turnUrl": TURN_URL},
            "messages": [
                {"text": 5},
                {"text": "  first  "},
                {"text": "   "},
                {"text": None},
                {"text": ["x"]},
                {"text": "second"},
            ],
        }
    )
    assert [m.text for m in t.messages] == [
        None,
        "  first  ",
        "   ",
        None,
        None,
        "second",
    ]
    assert t.text == "first\nsecond"


def test_turn_text_is_capped_and_none_when_empty():
    assert turn(texts=("x" * 1500,)).text == "x" * 1000
    assert turn(texts=()).text is None
    assert turn(texts=("  ",)).text is None


# --- chat disabled -------------------------------------------------------------


def test_chat_disabled_ignores_the_wiring():
    env = Env(chat_enabled=False)
    env.process(turn([image()]))
    assert env.client.sent == [(ACK, "t1:ack"), (FALLBACK, "t1:result")]
    assert env.agent.calls == [] and env.analysed == [] and len(env.graph_runs) == 1
    assert env.state() is None


# --- photo turns ---------------------------------------------------------------


def test_photo_turn_sends_ack_and_one_chat_message():
    env = Env()
    with structlog.testing.capture_logs() as logs:
        env.process(turn([image()]))
    (ack, chat) = env.client.sent
    assert ack == (ACK, "t1:ack")
    text, key = chat
    assert key == "t1:chat"
    assert text.startswith("Here is what I found.")
    assert "Coat L1, 20 USD, Shop\nhttps://shop.example/coat/1" in text
    assert "Coat L2, 30 USD, Shop\nhttps://shop.example/coat/2" in text
    assert env.client.completed == [("completed", None)]
    assert len(env.analysed) == 1 and env.graph_runs == []
    (call,) = env.agent.calls
    assert call.event == "photo" and call.new_text == PERSON_TEXT
    assert call.tools is env.tools_built[0]
    state = env.state()
    assert [g.class_name for g in state.garments] == ["outer"]
    assert len(state.listings) == len(WIDE)
    assert [(m.role, m.text) for m in state.messages] == [
        ("person", PERSON_TEXT),
        ("agent", "Here is what I found."),
    ]
    assert [e["outcome"] for e in logs if e["event"] == "keiki_turn"] == ["chat"]


def test_photo_without_caption_stores_no_person_message():
    env = Env()
    env.process(turn([image()], texts=()))
    assert env.agent.calls[0].new_text is None
    assert [m.role for m in env.state().messages] == ["agent"]


def test_several_photos_use_the_first_and_say_so():
    env = Env()
    env.process(turn([image(FIRST_URL), image(SECOND_URL, "image/jpeg")]))
    assert env.client.downloads == [FIRST_URL]
    assert env.client.sent[1][0].startswith("I used the first photo. Here is")


def test_a_photo_beside_a_pdf_is_used_without_a_note():
    env = Env()
    env.process(turn([image(mime="application/pdf"), image(SECOND_URL)]))
    assert env.client.downloads == [SECOND_URL]
    assert env.client.sent[1][0].startswith("Here is what I found.")


def test_agent_failure_after_photo_falls_back_to_the_result_text():
    env = Env(agent=ScriptedChatAgent(error=ChatFailed()))
    with structlog.testing.capture_logs() as logs:
        env.process(turn([image()]))
    assert env.client.sent == [(ACK, "t1:ack"), (FALLBACK, "t1:chat")]
    assert len(env.analysed) == 1 and env.graph_runs == []
    assert env.client.completed == [("completed", None)]
    assert [e["outcome"] for e in logs if e["event"] == "keiki_turn"] == [
        "chat-fallback"
    ]
    assert [m.role for m in env.state().messages] == ["person"]


def test_fallback_after_several_photos_keeps_the_note_within_the_cap():
    env = Env(agent=ScriptedChatAgent(error=ChatFailed()))
    env.process(turn([image(FIRST_URL), image(SECOND_URL)]))
    text = env.client.sent[1][0]
    assert text.startswith("I used the first photo.\n\n") and FALLBACK in text
    assert len(text) <= 1500


def test_agent_timeout_after_photo_falls_back():
    class Slow(ScriptedChatAgent):
        async def reply(self, **kwargs):
            await asyncio.sleep(5)

    env = Env(agent=Slow(), chat_timeout_seconds=0.05)
    env.process(turn([image()]))
    assert env.client.sent[-1] == (FALLBACK, "t1:chat")
    assert env.client.completed == [("completed", None)]


def test_an_empty_render_falls_back():
    env = Env(agent=ScriptedChatAgent([AgentReply(text="https://x.example")]))
    env.process(turn([image()]))
    assert env.client.sent[-1] == (FALLBACK, "t1:chat")


def test_pipeline_quota_keeps_the_quota_failure():
    from coolhunter_api.platform.errors import SearchCapExhausted

    async def analyse(photo):
        raise SearchCapExhausted

    env = Env(analyse=analyse)
    env.process(turn([image()]))
    assert env.client.sent == [(ACK, "t1:ack"), (FAILURES["quota"], "t1:chat")]
    assert env.client.completed == [("failed", "quota")]
    assert env.agent.calls == []


def test_chat_send_failure_resends_under_the_chat_key():
    env = Env(client=FakeClient(fail_send_at={1}))
    env.process(turn([image()]))
    assert [k for _, k in env.client.sent] == ["t1:ack", "t1:chat", "t1:chat"]
    assert env.client.sent[-1][0] == FAILURES["error"]
    assert env.client.completed == [("failed", "error")]
    assert [m.role for m in env.state().messages] == ["person"]


def test_band_line_is_rendered_from_the_store_not_the_agent_text():
    class Banding(ScriptedChatAgent):
        async def reply(self, *, state, new_text, event, tools):
            await tools.price_bands(1)
            return AgentReply(text="Your budget? around $999 maybe.")

    env = Env(agent=Banding())
    env.process(turn([image()]))
    text = env.client.sent[1][0]
    assert "$999" not in text
    assert text.endswith(
        "Budget for outer (Other): 1) around $30  2) around $80  3) around $180"
        " — reply with 1, 2 or 3 or a max price"
    )


# --- text turns ----------------------------------------------------------------


def test_text_turn_with_memory_sends_one_chat_message():
    env = Env(
        agent=ScriptedChatAgent([AgentReply(text="Try these.", listing_ids=("1-3",))])
    )
    env.seed()
    env.process(turn())
    assert env.client.sent == [
        ("Try these.\n\nCoat L3, 45 USD, Shop\nhttps://shop.example/coat/3", "t1:chat")
    ]
    assert env.client.completed == [("completed", None)]
    (call,) = env.agent.calls
    assert call.event == "text" and call.new_text == PERSON_TEXT
    assert env.analysed == [] and env.client.downloads == []
    assert [(m.role, m.text) for m in env.state().messages] == [
        ("person", PERSON_TEXT),
        ("agent", "Try these."),
    ]


def test_text_turn_renders_listings_found_by_a_correction_this_turn():
    class Correcting(ScriptedChatAgent):
        async def reply(self, *, state, new_text, event, tools):
            stored = await env.store.load(KEY)
            kept = [stored.listings["1-1"]]
            await env.store.save_listings(KEY, 1, kept, "found", T0)
            return AgentReply(text="New ones.", listing_ids=("1-1", "1-2"))

    env = Env(agent=Correcting())
    env.seed()
    env.process(turn())
    text = env.client.sent[0][0]
    assert "coat/1" in text and "coat/2" not in text


def test_text_turn_without_memory_gets_help():
    env = Env()
    env.process(turn())
    assert env.client.sent == [(HELP, "t1:chat")]
    assert env.agent.calls == []
    assert env.state() is None
    assert env.client.completed == [("completed", None)]


def test_text_turn_with_an_empty_session_gets_help():
    env = Env()
    asyncio.run(env.store.start_session(KEY, [], [], T0))
    env.process(turn())
    assert env.client.sent == [(HELP, "t1:chat")]


def test_turn_without_text_or_attachment_gets_help():
    env = Env()
    env.seed()
    env.process(turn(texts=()))
    assert env.client.sent == [(HELP, "t1:chat")]
    assert env.agent.calls == []


def test_unsupported_attachment_only_gets_help():
    env = Env()
    env.seed()
    with structlog.testing.capture_logs() as logs:
        env.process(turn([image(mime="application/pdf")]))
    assert env.client.sent == [(HELP, "t1:chat")]
    assert env.client.downloads == [] and env.agent.calls == []
    assert [e["outcome"] for e in logs if e["event"] == "keiki_turn"] == ["help"]


def test_agent_failure_on_text_sends_the_error_text():
    env = Env(agent=ScriptedChatAgent(error=ChatFailed()))
    env.seed()
    env.process(turn())
    assert env.client.sent == [(FAILURES["error"], "t1:chat")]
    assert env.client.completed == [("failed", "error")]


def test_forget_me_leaves_nothing_stored():
    class Forgetting(ScriptedChatAgent):
        async def reply(self, *, state, new_text, event, tools):
            await tools.forget_me()
            return AgentReply(text="Done, I forgot everything.", listing_ids=("1-1",))

    env = Env(agent=Forgetting())
    env.seed()
    env.process(turn())
    assert env.client.sent == [("Done, I forgot everything.", "t1:chat")]
    assert env.state() is None


# --- privacy -------------------------------------------------------------------


def test_the_store_holds_only_the_keyed_hash():
    env = Env()
    env.process(turn([image()]))
    assert set(env.store._head) == {KEY}
    assert CONVERSATION not in repr(vars(env.store))
    assert SECRET not in repr(vars(env.store))


@pytest.mark.parametrize("photo", [True, False])
def test_logs_hold_no_id_secret_text_or_link(photo):
    env = Env()
    if not photo:
        env.seed()
    with structlog.testing.capture_logs() as logs:
        env.process(turn([image()] if photo else ()))
    dump = str(logs)
    for secret in (
        CONVERSATION,
        KEY,
        SECRET,
        TOKEN,
        PERSON_TEXT,
        "Here is what I found",
        "shop.example",
        FIRST_URL,
        TURN_URL,
    ):
        assert secret not in dump


def test_chat_needs_the_signing_secret():
    with pytest.raises(RuntimeError, match="signing secret"):
        Env(keiki_signing_secret=None)


# --- the agent text is stored under the lock, for the session it answered -------


@pytest.mark.parametrize("photo", [True, False])
def test_a_new_photo_before_the_write_gets_no_agent_text(photo):
    env = Env()

    async def new_session():
        await env.store.start_session(KEY, [], [], T0)

    env.client.on_chat = new_session
    if not photo:
        env.seed()
    env.process(turn([image()] if photo else ()))
    assert env.client.completed == [("completed", None)]
    assert [m.role for m in env.state().messages] == ["person"]


@pytest.mark.parametrize("photo", [True, False])
def test_a_forget_before_the_write_recreates_nothing(photo):
    env = Env()

    async def forget():
        await env.store.forget(KEY)

    env.client.on_chat = forget
    if not photo:
        env.seed()
    env.process(turn([image()] if photo else ()))
    assert env.client.completed == [("completed", None)]
    assert env.state() is None


def test_a_store_failure_after_the_send_still_completes():
    class FailingAgentWrites(InMemoryConversationStore):
        async def append_message(self, conversation_key, message):
            if message.role == "agent":
                raise UpstreamError("")
            await super().append_message(conversation_key, message)

    env = Env()
    env.store = FailingAgentWrites()
    env.proc._chat = ChatWiring(
        store=env.store,
        agent=env.agent,
        tools=env.proc._chat.tools,
        analyse=env.proc._chat.analyse,
        clock=env.clock,
    )
    env.seed()
    with structlog.testing.capture_logs() as logs:
        env.process(turn())
    assert [k for _, k in env.client.sent] == ["t1:chat"]
    assert env.client.completed == [("completed", None)]
    assert "keiki_store_failed" in [e["event"] for e in logs]


# --- timeouts, concurrency and cancellation --------------------------------------


def test_turn_timeout_during_the_agent_still_sends_the_fallback():
    class Slow(ScriptedChatAgent):
        async def reply(self, **kwargs):
            await asyncio.sleep(5)

    env = Env(agent=Slow(), chat_timeout_seconds=30, keiki_turn_timeout_seconds=0.2)
    with structlog.testing.capture_logs() as logs:
        env.process(turn([image()]))
    assert env.client.sent == [(ACK, "t1:ack"), (FALLBACK, "t1:chat")]
    assert env.client.completed == [("completed", None)]
    assert [e["outcome"] for e in logs if e["event"] == "keiki_turn"] == [
        "chat-fallback"
    ]


def test_turn_timeout_during_a_text_turn_is_a_timeout():
    class Slow(ScriptedChatAgent):
        async def reply(self, **kwargs):
            await asyncio.sleep(5)

    env = Env(agent=Slow(), chat_timeout_seconds=30, keiki_turn_timeout_seconds=0.1)
    env.seed()
    env.process(turn())
    assert env.client.sent == [(FAILURES["timeout"], "t1:chat")]
    assert env.client.completed == [("failed", "timeout")]


def test_chat_turns_of_one_conversation_are_serialised():
    seen = {"inside": 0, "peak": 0}

    class Tracking(ScriptedChatAgent):
        async def reply(self, **kwargs):
            seen["inside"] += 1
            seen["peak"] = max(seen["peak"], seen["inside"])
            await asyncio.sleep(0.02)
            seen["inside"] -= 1
            return AgentReply(text="ok")

    env = Env(agent=Tracking())
    env.seed()

    async def go():
        await asyncio.gather(
            env.proc.process(turn(turn_id="a"), TOKEN),
            env.proc.process(turn(turn_id="b"), TOKEN),
        )

    asyncio.run(go())
    assert seen["peak"] == 1
    assert env.client.completed == [("completed", None)] * 2


@pytest.mark.parametrize("photo", [True, False])
def test_cancellation_during_a_chat_turn_propagates_without_completing(photo):
    async def go():
        entered = asyncio.Event()

        class Waiting(ScriptedChatAgent):
            async def reply(self, **kwargs):
                entered.set()
                await asyncio.sleep(5)

        env = Env(agent=Waiting())
        if not photo:
            await env.aseed()
        task = asyncio.create_task(
            env.proc.process(turn([image()] if photo else ()), TOKEN)
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return env

    env = asyncio.run(go())
    assert env.client.completed == []
    assert [k for _, k in env.client.sent] == (["t1:ack"] if photo else [])
