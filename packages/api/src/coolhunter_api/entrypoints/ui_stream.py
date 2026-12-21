"""The Vercel AI SDK's UI message stream out, and useChat's request body in.

Pinned to the AI SDK docs (https://ai-sdk.dev/docs/ai-sdk-ui/stream-protocol):
the response is Server-Sent Events, one `data: <json>` event per part, declared
with the `x-vercel-ai-ui-message-stream: v1` header and ended by `data: [DONE]`.
A turn goes out as

    start {messageId} -> text-start / text-delta / text-end -> data-* ... -> finish

with the TurnResult's data parts passed on as they are. Only fields the docs mark
as part of each chunk are sent (`finish` carries none: its fields are optional).

The request is what DefaultChatTransport POSTs: {id, messages, trigger,
messageId, ...body}, where each message is a UIMessage {id, role, parts}. A
selfie arrives as a file part, {type: "file", mediaType, url}, whose url is the
Blob pathname (or a private Blob URL), or whose providerMetadata.coolhunter
.pathname carries it. Image bytes are never accepted: a data: URL is refused.

Everything here is pure: no I/O, no clock.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from pydantic import JsonValue

from coolhunter_api.application.ports import ConversationMessage, is_selfie_of
from coolhunter_api.application.product_search_pages import legacy_search_id
from coolhunter_api.entrypoints.shopper_graph import TurnResult
from coolhunter_api.platform.errors import AppError, InvalidPhoto

MEDIA_TYPE = "text/event-stream"
STREAM_HEADERS: Mapping[str, str] = {
    "x-vercel-ai-ui-message-stream": "v1",
    "cache-control": "no-cache",
    # proxies must pass each event on at once, not buffer the stream
    "x-accel-buffering": "no",
}
DONE = b"data: [DONE]\n\n"

MAX_TEXT_CHARS = 4000
# chat and message ids: the AI SDK's generated ids, UUIDs and the like
_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
# a private store's host: <store id>.private.blob.vercel-storage.com
_BLOB_HOST = re.compile(r"^[a-z0-9]+\.private\.blob\.vercel-storage\.com$")
PATHNAME_PROVIDER = "coolhunter"

Part = Mapping[str, JsonValue]


class InvalidChatRequest(AppError):
    """The body is not a chat request this API can answer."""

    status = 422
    slug = "invalid-request"


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """One user turn: the conversation (the chat's id), the message, and its selfie."""

    conversation_id: str
    message_id: str
    text: str
    selfie: str | None


def encode(part: Part) -> bytes:
    """One SSE event carrying one stream part."""
    data = json.dumps(part, ensure_ascii=False, separators=(",", ":"))
    return f"data: {data}\n\n".encode()


def start_chunk(message_id: str) -> bytes:
    """Opens the assistant message; the client gives it this id."""
    return encode({"type": "start", "messageId": message_id})


def turn_chunks(result: TurnResult) -> tuple[bytes, ...]:
    """Everything after `start`: the text as one block, the data parts, finish, [DONE]."""
    chunks: list[bytes] = []
    if result.text:
        text_id = "text-0"
        chunks += [
            encode({"type": "text-start", "id": text_id}),
            encode({"type": "text-delta", "id": text_id, "delta": result.text}),
            encode({"type": "text-end", "id": text_id}),
        ]
    chunks += [encode(part) for part in result.parts]
    chunks += [encode({"type": "finish"}), DONE]
    return tuple(chunks)


def error_chunks(error_text: str) -> tuple[bytes, ...]:
    """A turn that failed after the stream began: an error part, then [DONE]."""
    return (encode({"type": "error", "errorText": error_text}), DONE)


def _served_part(
    message: ConversationMessage, index: int, part: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """A stored part as served; a search part stored before searches had ids gets
    its legacy reference, so every served search can be paged. The store keeps
    the part as it was."""
    data = part.get("data")
    if (
        part.get("type") == "data-products"
        and isinstance(data, dict)
        and not isinstance(data.get("search_id"), str)
    ):
        return {**part, "data": {**data, "search_id": legacy_search_id(message, index)}}
    return dict(part)


def ui_message(message: ConversationMessage) -> dict[str, JsonValue]:
    """A stored message as an AI SDK UIMessage: {id, role, parts}."""
    parts: list[JsonValue] = []
    if message.text:
        parts.append({"type": "text", "text": message.text})
    parts += [_served_part(message, i, part) for i, part in enumerate(message.parts)]
    return {"id": message.id, "role": message.role, "parts": parts}


def is_chat_id(value: object) -> bool:
    """A chat, conversation or message id as the chat app makes them."""
    return isinstance(value, str) and _ID.match(value) is not None


def _id(value: Any) -> str:
    if not is_chat_id(value):
        raise InvalidChatRequest("not a usable id")
    return value


def _pathname_of(url: str) -> str:
    """The Blob pathname a file part's url names: a bare pathname or a private URL."""
    if "://" not in url and not url.startswith(("data:", "blob:", "/")):
        return url
    split = urlsplit(url)
    if split.scheme == "https" and _BLOB_HOST.match(split.hostname or ""):
        if split.query or split.fragment:
            raise InvalidPhoto("not a selfie pathname")
        return unquote(split.path.removeprefix("/"))
    raise InvalidPhoto("not a selfie pathname")


def _selfie(part: Mapping[str, Any], owner: str) -> str:
    media_type = part.get("mediaType")
    if not isinstance(media_type, str) or not (
        media_type == "image" or media_type.startswith("image/")
    ):
        raise InvalidPhoto("only images can be sent")
    metadata = part.get("providerMetadata")
    ours = metadata.get(PATHNAME_PROVIDER) if isinstance(metadata, Mapping) else None
    named = ours.get("pathname") if isinstance(ours, Mapping) else None
    url = part.get("url")
    if isinstance(named, str):
        pathname = named
    elif isinstance(url, str):
        pathname = _pathname_of(url)
    else:
        raise InvalidPhoto("not a selfie pathname")
    if not is_selfie_of(pathname, owner):
        raise InvalidPhoto("not this user's selfie")
    return pathname


def parse_chat_request(body: Any, owner: str) -> ChatRequest:
    """Read the turn from a useChat body. `owner` is the signed-in Clerk user id.

    Raises InvalidChatRequest for a malformed body, InvalidPhoto for a file
    that is not one image under selfies/{owner}/.
    """
    if not isinstance(body, Mapping):
        raise InvalidChatRequest("the body is not an object")
    conversation_id = _id(body.get("id"))
    messages = body.get("messages")
    if not isinstance(messages, list):
        raise InvalidChatRequest("no messages")
    message = next(
        (
            m
            for m in reversed(messages)
            if isinstance(m, Mapping) and m.get("role") == "user"
        ),
        None,
    )
    if message is None:
        raise InvalidChatRequest("no user message")
    message_id = _id(message.get("id"))
    parts = message.get("parts")
    if not isinstance(parts, list):
        raise InvalidChatRequest("the message has no parts")
    texts: list[str] = []
    selfies: list[str] = []
    for part in parts:
        if not isinstance(part, Mapping):
            raise InvalidChatRequest("a part is not an object")
        kind = part.get("type")
        if kind == "text":
            text = part.get("text")
            if not isinstance(text, str):
                raise InvalidChatRequest("a text part has no text")
            if text.strip():
                texts.append(text.strip())
        elif kind == "file":
            selfies.append(_selfie(part, owner))
    if len(selfies) > 1:
        raise InvalidPhoto("one selfie at a time")
    text = "\n".join(texts)
    if len(text) > MAX_TEXT_CHARS:
        raise InvalidChatRequest("the message is too long")
    if not text and not selfies:
        raise InvalidChatRequest("the message is empty")
    return ChatRequest(
        conversation_id=conversation_id,
        message_id=message_id,
        text=text,
        selfie=selfies[0] if selfies else None,
    )
