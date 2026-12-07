"""The Keiki turn: payload model and the processor that answers one turn.

`process` never raises (a cancellation excepted, which propagates without completing)
and completes the turn exactly once. Logs carry an outcome slug and the elapsed time,
never the turn, its text, URLs, ids or tokens. Reply texts come only from `keiki_reply`.
The turn timeout covers the whole run, including the wait for the one-at-a-time lock.

With `chat_enabled` and a `ChatWiring`, a turn is a step of a conversation: a photo
turn sends the working note and one chat message; a text turn sends one chat message
from the stored memory; with nothing stored the help text goes out. The Conversation
is stored only under its keyed hash. With chat disabled the wiring is ignored.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from coolhunter_api.application.chat_tools import ChatTools
from coolhunter_api.application.conversation_key import conversation_key
from coolhunter_api.application.conversation_rows import rows_from_report
from coolhunter_api.application.ports import (
    AgentReply,
    ChatAgent,
    Clock,
    ConversationState,
    ConversationStore,
)
from coolhunter_api.domain.conversation import ChatMessage
from coolhunter_api.domain.match import MatchReport
from coolhunter_api.domain.photo import Photo
from coolhunter_api.entrypoints.chat_reply import LIMIT, render
from coolhunter_api.entrypoints.keiki_reply import ACK, FAILURES, HELP, format_result
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.entrypoints.uploads import decode_photo
from coolhunter_api.infrastructure.keiki import KeikiClient, KeikiError
from coolhunter_api.platform.errors import (
    InvalidPhoto,
    PhotoTooLarge,
    SearchCapExhausted,
)
from coolhunter_api.platform.settings import Settings

_log = structlog.get_logger()

_DEDUPE_TTL_SECONDS = 3600
_CLOSE_SECONDS = 30
_MIME_CLAMP = 40
_MIME_LIST_MAX = 5
_IMAGE_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
)
_MAX_TURN_TEXT = 1000
_FIRST_PHOTO = "I used the first photo."

GraphRunner = Callable[[Photo], Awaitable[MatchResponse]]
PhotoAnalyser = Callable[[Photo], Awaitable[MatchReport]]


@dataclass(frozen=True)
class ChatWiring:
    """What a chat turn needs. `tools` builds a fresh ChatTools for one turn's key."""

    store: ConversationStore
    agent: ChatAgent
    tools: Callable[[str], ChatTools]
    analyse: PhotoAnalyser
    clock: Clock


def _items(value: Any) -> list[Any]:
    """A list of objects: null, a non-list or a non-object item degrades to empty."""
    if not isinstance(value, list):
        return []
    return [item if isinstance(item, dict) else {} for item in value]


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


class Attachment(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str | None = None
    mime_type: str | None = Field(None, alias="mimeType")
    size: float | None = None
    url: str = ""

    @field_validator("id", mode="before")
    @classmethod
    def _id(cls, value: Any) -> str | None:
        return str(value) if isinstance(value, str | int) else None

    @field_validator("size", mode="before")
    @classmethod
    def _size(cls, value: Any) -> float | None:
        ok = isinstance(value, int | float) and not isinstance(value, bool)
        return value if ok else None

    @field_validator("mime_type", mode="before")
    @classmethod
    def _mime(cls, value: Any) -> str | None:
        return _text(value)

    @field_validator("url", mode="before")
    @classmethod
    def _url(cls, value: Any) -> str:
        return _text(value) or ""


class Message(BaseModel):
    text: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str | None:
        return _text(value)

    @field_validator("attachments", mode="before")
    @classmethod
    def _attachments(cls, value: Any) -> list[Any]:
        return _items(value)


class KeikiTurn(BaseModel):
    """Only `turnId` and `keiki.turnUrl` are strictly required: without them the turn
    cannot be answered. Everything else odd degrades to the help or error reply."""

    model_config = ConfigDict(populate_by_name=True)

    turn_id: str = Field(alias="turnId")
    conversation_id: str = Field(alias="conversationId")
    held_back: bool = Field(False, alias="heldBack")
    turn_url: str
    messages: list[Message] = Field(default_factory=list)

    @field_validator("turn_id", "conversation_id", mode="before")
    @classmethod
    def _ids(cls, value: Any) -> Any:
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        return value

    @field_validator("held_back", mode="before")
    @classmethod
    def _held_back(cls, value: Any) -> bool:
        return value is True

    @field_validator("messages", mode="before")
    @classmethod
    def _messages(cls, value: Any) -> list[Any]:
        return _items(value)

    @property
    def text(self) -> str | None:
        """The turn's non-empty texts, one per line, capped; None when there are none."""
        texts = (m.text.strip() for m in self.messages if m.text)
        joined = "\n".join(t for t in texts if t)[:_MAX_TURN_TEXT].strip()
        return joined or None

    @model_validator(mode="before")
    @classmethod
    def _flatten_turn_url(cls, data: Any) -> Any:
        if isinstance(data, dict) and "turn_url" not in data:
            keiki = data.get("keiki")
            if isinstance(keiki, dict) and "turnUrl" in keiki:
                data = {**data, "turn_url": keiki["turnUrl"]}
        return data


@dataclass(frozen=True)
class _Reply:
    """A rendered chat message, the agent text to store and the session it answers."""

    message: str
    said: str | None
    session: int | None


def _fallback(report: MatchReport, note: str | None) -> str:
    """Today's result text from the same analysis, the note kept within the cap."""
    response = MatchResponse.from_report(report)
    if note is None:
        return format_result(response)
    return f"{note}\n\n{format_result(response, LIMIT - len(note) - 2)}"


class _Failure(Exception):
    """A turn that ends in a failure text; carries only the slug."""

    def __init__(self, slug: str, key: str = "result") -> None:
        super().__init__(slug)
        self.slug = slug
        self.key = key


class TurnProcessor:
    def __init__(
        self,
        client: KeikiClient,
        graph_runner: GraphRunner,
        redis: Any,
        settings: Settings,
        chat: ChatWiring | None = None,
    ) -> None:
        self._client = client
        self._runner = graph_runner
        self._redis = redis
        self._settings = settings
        self._lock = asyncio.Lock()
        self._paired = False
        self._chat = chat if settings.chat_enabled else None
        self._secret = ""
        if self._chat is not None:
            secret = settings.keiki_signing_secret
            if secret is None or not secret.get_secret_value():
                raise RuntimeError("keiki signing secret missing")
            self._secret = secret.get_secret_value()

    async def accept(self, turn: KeikiTurn, token: str) -> bool:
        configured = self._settings.keiki_conversation_id
        if configured is None:
            if self._settings.keiki_pairing and not self._paired:
                self._paired = True
                print(turn.conversation_id, flush=True)  # setup only
            return self._ignored("unpaired")
        if turn.conversation_id != configured:
            return self._ignored("conversation")
        if not self._client.check_url(turn.turn_url):
            return self._ignored("host")
        try:
            fresh = await self._redis.set(
                f"keiki:turn:{turn.turn_id}", "1", nx=True, ex=_DEDUPE_TTL_SECONDS
            )
        except Exception:  # noqa: BLE001 - the slug is the only trace
            _log.warning("keiki_dedupe_failed")
            return False
        return bool(fresh) or self._ignored("duplicate")

    @staticmethod
    def _ignored(reason: str) -> bool:
        _log.info("keiki_turn", outcome="ignored", reason=reason)
        return False

    async def process(self, turn: KeikiTurn, token: str) -> None:
        started = time.monotonic()
        key = "result" if self._chat is None else "chat"
        outcome, status = "completed", "completed"
        try:
            if self._chat is None:
                await self._run(turn, token)
            else:
                outcome = await self._run_chat(turn, token, self._chat)
        except _Failure as failure:
            outcome, status, key = failure.slug, "failed", failure.key
        except TimeoutError:
            outcome, status = "timeout", "failed"
        except SearchCapExhausted:
            outcome, status = "quota", "failed"
        except Exception:  # noqa: BLE001 - any other error is one generic failure
            outcome, status = "error", "failed"
        try:
            # The closing calls are bounded so a stuck Keiki cannot hold the turn open.
            async with asyncio.timeout(_CLOSE_SECONDS):
                if status == "failed":
                    await self._send(turn, token, FAILURES[outcome], key)
                await self._complete(turn, token, status, outcome)
        except TimeoutError:
            _log.warning("keiki_close_timeout")
        _log.info("keiki_turn", outcome=outcome, elapsed=time.monotonic() - started)

    async def _run(self, turn: KeikiTurn, token: str) -> None:
        attachments = [a for m in turn.messages for a in m.attachments]
        if len(attachments) != 1 or attachments[0].mime_type not in _IMAGE_TYPES:
            self._log_help(turn, attachments)
            if not await self._send(turn, token, HELP, "result"):
                raise _Failure("error", "error")
            return
        attachment = attachments[0]
        if not self._client.check_url(attachment.url):
            raise _Failure("error")
        async with asyncio.timeout(self._settings.keiki_turn_timeout_seconds):
            await self._send(turn, token, ACK, "ack")
            photo = await self._photo(attachment)
            async with self._lock:
                result = await self._runner(photo)
            text = format_result(result)
        if not await self._send(turn, token, text, "result"):
            raise _Failure("error", "error")

    @staticmethod
    def _log_help(
        turn: KeikiTurn, attachments: list[Attachment], reason: str | None = None
    ) -> None:
        _log.info(
            "keiki_help",
            messages=len(turn.messages),
            attachments=len(attachments),
            mime_types=sorted(
                (a.mime_type or "none")[:_MIME_CLAMP] for a in attachments
            )[:_MIME_LIST_MAX],
            reason=reason
            or (
                "no-attachment"
                if not attachments
                else "several-attachments"
                if len(attachments) > 1
                else "unsupported-type"
            ),
        )

    async def _photo(self, attachment: Attachment) -> Photo:
        limit = self._settings.upload_max_bytes
        try:
            data = await self._client.download(attachment.url, limit)
            return await decode_photo(data, limit, self._settings.upload_max_pixels)
        except (KeikiError, InvalidPhoto, PhotoTooLarge) as error:
            raise _Failure("error", "chat" if self._chat else "result") from error

    # --- chat turns ---------------------------------------------------------------

    async def _run_chat(self, turn: KeikiTurn, token: str, chat: ChatWiring) -> str:
        """Answer one chat turn; returns the outcome slug."""
        attachments = [a for m in turn.messages for a in m.attachments]
        images = [a for a in attachments if a.mime_type in _IMAGE_TYPES]
        key = conversation_key(turn.conversation_id, self._secret)
        text = turn.text
        if images:
            note = _FIRST_PHOTO if len(images) > 1 else None
            return await self._photo_turn(turn, token, chat, key, images[0], text, note)
        if attachments or text is None:
            self._log_help(turn, attachments, None if attachments else "no-text")
            await self._send_chat(turn, token, HELP)
            return "help"
        return await self._text_turn(turn, token, chat, key, text)

    async def _photo_turn(
        self,
        turn: KeikiTurn,
        token: str,
        chat: ChatWiring,
        key: str,
        image: Attachment,
        text: str | None,
        note: str | None,
    ) -> str:
        """ACK, then one message: the agent's reply, or the result text if it fails.

        Once the photo is analysed, the turn timeout firing still sends the result text.
        """
        if not self._client.check_url(image.url):
            raise _Failure("error", "chat")
        fallback: str | None = None
        deadline = asyncio.timeout(self._settings.keiki_turn_timeout_seconds)
        try:
            async with deadline:
                await self._send(turn, token, ACK, "ack")
                photo = await self._photo(image)
                async with self._lock:
                    report = await chat.analyse(photo)
                    fallback = _fallback(report, note)
                    reply = await self._photo_reply(chat, key, report, text, note)
                    deadline.reschedule(None)
                    if reply is None:
                        await self._send_chat(turn, token, fallback)
                        return "chat-fallback"
                    await self._send_chat(turn, token, reply.message)
                    await self._store_agent(chat, key, reply)
                    return "chat"
        except TimeoutError:
            if fallback is None or not deadline.expired():
                raise
            await self._send_chat(turn, token, fallback)
            return "chat-fallback"

    async def _photo_reply(
        self,
        chat: ChatWiring,
        key: str,
        report: MatchReport,
        text: str | None,
        note: str | None,
    ) -> _Reply | None:
        """Store the session and ask the agent; None when anything fails."""
        try:
            garments, listings = rows_from_report(report)
            await chat.store.start_session(key, garments, listings, chat.clock.now())
            if text:
                await self._store_person(chat, key, text)
            state = await chat.store.load(key)
            return await self._agent_reply(chat, key, state, text, "photo", note)
        except Exception:  # noqa: BLE001 - the person still gets the Matches
            _log.warning("keiki_chat_failed")
            return None

    async def _text_turn(
        self, turn: KeikiTurn, token: str, chat: ChatWiring, key: str, text: str
    ) -> str:
        """One message from the stored memory; HELP when nothing is stored."""
        async with asyncio.timeout(
            self._settings.keiki_turn_timeout_seconds
        ) as deadline:
            async with self._lock:
                state = await chat.store.load(key)
                if state is None or not state.garments:
                    deadline.reschedule(None)
                    self._log_help(turn, [], "no-memory")
                    await self._send_chat(turn, token, HELP)
                    return "help"
                await self._store_person(chat, key, text)
                try:
                    reply = await self._agent_reply(
                        chat, key, state, text, "text", None
                    )
                except Exception as error:  # the agent failed: the error text goes out
                    _log.warning("keiki_chat_failed")
                    raise _Failure("error", "chat") from error
                deadline.reschedule(None)
                await self._send_chat(turn, token, reply.message)
                await self._store_agent(chat, key, reply)
                return "chat"

    async def _agent_reply(
        self,
        chat: ChatWiring,
        key: str,
        state: ConversationState | None,
        text: str | None,
        event: Literal["photo", "text"],
        note: str | None,
    ) -> _Reply:
        """Ask the agent, then render against the store as it is after its tools ran.

        Raises when the agent fails, times out or leaves nothing to say.
        """
        tools = chat.tools(key)
        async with asyncio.timeout(self._settings.chat_timeout_seconds):
            reply: AgentReply = await chat.agent.reply(
                state=state, new_text=text, event=event, tools=tools
            )
        after = await chat.store.load(key)
        if after is None:
            # forgotten this turn: answer with the text alone and store nothing more
            message = render(reply, _empty(chat.clock.now()), note=note)
            result = _Reply(message, None, None)
        else:
            message = render(reply, after, tools.banded, note)
            result = _Reply(message, reply.text.strip() or None, after.session)
        if not message:
            raise ValueError("nothing to say")
        return result

    async def _send_chat(self, turn: KeikiTurn, token: str, message: str) -> None:
        """The turn's one message; on failure the error text reuses the same key."""
        async with asyncio.timeout(_CLOSE_SECONDS):
            sent = await self._send(turn, token, message, "chat")
        if not sent:
            raise _Failure("error", "chat")

    @staticmethod
    async def _store_person(chat: ChatWiring, key: str, text: str) -> None:
        message = ChatMessage(role="person", text=text, at=chat.clock.now())
        await chat.store.append_message(key, message)

    @staticmethod
    async def _store_agent(chat: ChatWiring, key: str, reply: _Reply) -> None:
        """Store the sent agent text, only in the session it answered."""
        if reply.said is None:
            return
        try:
            now = await chat.store.load(key, message_limit=1)
            if now is None or now.session != reply.session:
                return  # forgotten, or a new photo since: nothing to attach it to
            message = ChatMessage(role="agent", text=reply.said, at=chat.clock.now())
            await chat.store.append_message(key, message)
        except Exception:  # noqa: BLE001 - the reply is already sent
            _log.warning("keiki_store_failed")

    async def _send(self, turn: KeikiTurn, token: str, text: str, kind: str) -> bool:
        try:
            await self._client.send_message(
                turn.turn_url, token, text, f"{turn.turn_id}:{kind}"
            )
        except Exception:  # noqa: BLE001 - the slug is the only trace
            _log.warning("keiki_send_failed")
            return False
        return True

    async def _complete(
        self, turn: KeikiTurn, token: str, status: str, outcome: str
    ) -> None:
        error = None if status == "completed" else outcome
        try:
            await self._client.complete(turn.turn_url, token, status, error)
        except Exception:  # noqa: BLE001 - the slug is the only trace
            _log.warning("keiki_complete_failed")


def _empty(at: datetime) -> ConversationState:
    """A state with nothing stored, to render a reply after `forget me`."""
    return ConversationState(
        session=0,
        garments=(),
        listings={},
        messages=(),
        corrections=(),
        budget=None,
        updated_at=at,
    )
