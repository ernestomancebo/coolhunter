"""The AI SDK UI message stream, and the useChat request body, as pure functions.

The wire format is pinned to https://ai-sdk.dev/docs/ai-sdk-ui/stream-protocol
(SSE `data: <json>` events, the `x-vercel-ai-ui-message-stream: v1` header, a
final `data: [DONE]`) and to DefaultChatTransport's body ({id, messages, trigger,
messageId}, with UIMessage parts such as {type: "file", mediaType, url}).
"""

import json
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.ports import ConversationMessage
from coolhunter_api.entrypoints.shopper_graph import TurnResult
from coolhunter_api.entrypoints.ui_stream import (
    DONE,
    MEDIA_TYPE,
    STREAM_HEADERS,
    ChatRequest,
    InvalidChatRequest,
    error_chunks,
    parse_chat_request,
    start_chunk,
    turn_chunks,
    ui_message,
)
from coolhunter_api.platform.errors import InvalidPhoto

OWNER = "user_2abc"
SELFIE = f"selfies/{OWNER}/0b7c-4d.jpg"
NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
PALETTE = {
    "type": "data-palette",
    "data": {"season": "Soft Autumn", "colours": ["#a0522d"], "confirmed": False},
}
STUDY = {"type": "data-study", "data": {"step": "playback"}}


def read_sse(chunks) -> list:
    """Parse an SSE byte stream back into events, the way the AI SDK client does."""
    raw = b"".join(chunks).decode("utf-8")
    assert raw.endswith("\n\n")
    events = []
    for block in raw.split("\n\n")[:-1]:
        lines = block.split("\n")
        assert len(lines) == 1 and lines[0].startswith("data: "), block
        payload = lines[0].removeprefix("data: ")
        events.append(payload if payload == "[DONE]" else json.loads(payload))
    return events


# --- the response stream


def test_the_stream_is_declared_as_a_v1_ui_message_stream():
    assert MEDIA_TYPE == "text/event-stream"
    assert STREAM_HEADERS["x-vercel-ai-ui-message-stream"] == "v1"
    assert STREAM_HEADERS["cache-control"] == "no-cache"


def test_a_turn_streams_start_one_text_block_its_data_parts_finish_and_done():
    result = TurnResult(text="You read as a Soft Autumn.", parts=(STUDY, PALETTE))

    events = read_sse([start_chunk("reply-1"), *turn_chunks(result)])

    text_id = events[1]["id"]
    assert events == [
        {"type": "start", "messageId": "reply-1"},
        {"type": "text-start", "id": text_id},
        {"type": "text-delta", "id": text_id, "delta": "You read as a Soft Autumn."},
        {"type": "text-end", "id": text_id},
        STUDY,
        PALETTE,
        {"type": "finish"},
        "[DONE]",
    ]
    assert text_id


def test_a_reply_without_data_parts_streams_just_the_text():
    events = read_sse(turn_chunks(TurnResult(text="Got it.")))

    assert [e if e == "[DONE]" else e["type"] for e in events] == [
        "text-start",
        "text-delta",
        "text-end",
        "finish",
        "[DONE]",
    ]


def test_text_with_newlines_and_unicode_stays_one_event_per_part():
    text = 'Line one\nline two: "quoted" — café 🎨\n\nend'

    events = read_sse(turn_chunks(TurnResult(text=text)))

    assert events[1]["delta"] == text


def test_data_parts_go_out_as_they_are():
    odd = {"type": "data-profile", "data": {"summary": "", "nested": {"n": [1, 2.5]}}}

    events = read_sse(turn_chunks(TurnResult(text="ok", parts=(odd,))))

    assert odd in events


def test_a_failed_turn_streams_an_error_part_then_done():
    events = read_sse(error_chunks("Something went wrong."))

    assert events == [{"type": "error", "errorText": "Something went wrong."}, "[DONE]"]


def test_done_is_the_protocols_terminator():
    assert DONE == b"data: [DONE]\n\n"


# --- history in the UIMessage shape


def test_a_stored_message_reads_back_as_a_ui_message_with_its_data_parts():
    message = ConversationMessage(
        id="reply-1",
        role="assistant",
        text="You read as a Soft Autumn.",
        parts=(STUDY, PALETTE),
        created_at=NOW,
    )

    assert ui_message(message) == {
        "id": "reply-1",
        "role": "assistant",
        "parts": [
            {"type": "text", "text": "You read as a Soft Autumn."},
            STUDY,
            PALETTE,
        ],
    }


def test_a_message_with_no_text_has_only_its_data_parts():
    message = ConversationMessage(
        id="m1", role="user", text="", parts=(STUDY,), created_at=NOW
    )

    assert ui_message(message)["parts"] == [STUDY]


# --- the request body


def body(*messages, id="chat-1", trigger="submit-message", **extra):
    return {
        "id": id,
        "messages": list(messages),
        "trigger": trigger,
        "messageId": None,
        **extra,
    }


def user(text=None, *files, id="u1"):
    parts = [] if text is None else [{"type": "text", "text": text}]
    return {"id": id, "role": "user", "parts": [*parts, *files]}


def assistant(text, id="a1"):
    return {"id": id, "role": "assistant", "parts": [{"type": "text", "text": text}]}


def image(url=SELFIE, media_type="image/jpeg", **extra):
    return {"type": "file", "mediaType": media_type, "url": url, **extra}


def test_the_last_user_message_is_the_turn():
    parsed = parse_chat_request(
        body(user("hi", id="u1"), assistant("hello"), user("size M", id="u2")),
        OWNER,
    )

    assert parsed == ChatRequest(
        conversation_id="chat-1", message_id="u2", text="size M", selfie=None
    )


def test_extra_fields_assistant_ui_sends_are_ignored():
    parsed = parse_chat_request(
        body(user("hi"), system="You are helpful", tools={}, metadata={"x": 1}),
        OWNER,
    )

    assert parsed.text == "hi"


def test_several_text_parts_are_joined():
    message = user("size M")
    message["parts"].append({"type": "text", "text": "under 80"})

    assert parse_chat_request(body(message), OWNER).text == "size M\nunder 80"


def test_a_regenerate_reruns_the_last_user_message():
    parsed = parse_chat_request(
        body(user("hi", id="u7"), trigger="regenerate-message"), OWNER
    )

    assert parsed.message_id == "u7"


def test_a_selfie_pathname_in_the_file_url_is_taken():
    parsed = parse_chat_request(body(user(None, image())), OWNER)

    assert parsed.selfie == SELFIE
    assert parsed.text == ""


def test_a_private_blob_url_gives_its_pathname():
    url = f"https://abc123.private.blob.vercel-storage.com/{SELFIE}"

    assert parse_chat_request(body(user("here", image(url))), OWNER).selfie == SELFIE


def test_the_adapter_may_put_the_pathname_in_provider_metadata():
    file = image(
        url="blob:https://shopper.example.com/9f1c",
        providerMetadata={"coolhunter": {"pathname": SELFIE}},
    )

    assert parse_chat_request(body(user(None, file)), OWNER).selfie == SELFIE


@pytest.mark.parametrize(
    "url",
    [
        "selfies/user_other/0b7c.jpg",
        f"selfies/{OWNER}/nested/0b7c.jpg",
        f"selfies/{OWNER}/",
        f"selfies/{OWNER}/..",
        "conversations/k/c/crop.png",
        "data:image/png;base64,iVBORw0KGgo=",
        f"https://example.com/{SELFIE}",
        f"http://abc.private.blob.vercel-storage.com/{SELFIE}",
        "",
    ],
)
def test_a_file_that_is_not_this_users_selfie_is_refused(url):
    with pytest.raises(InvalidPhoto):
        parse_chat_request(body(user("here", image(url))), OWNER)


def test_a_file_that_is_not_an_image_is_refused():
    with pytest.raises(InvalidPhoto):
        parse_chat_request(body(user(None, image(media_type="application/pdf"))), OWNER)


def test_two_images_in_one_message_are_refused():
    with pytest.raises(InvalidPhoto):
        parse_chat_request(body(user(None, image(), image())), OWNER)


def test_unknown_part_types_are_skipped():
    message = user("hi")
    message["parts"].insert(0, {"type": "step-start"})
    message["parts"].append({"type": "data-whatever", "data": {}})

    assert parse_chat_request(body(message), OWNER).text == "hi"


@pytest.mark.parametrize(
    "broken",
    [
        None,
        [],
        "text",
        {"messages": [user("hi")]},
        body(user("hi"), id=""),
        body(user("hi"), id="has space"),
        body(user("hi"), id="x" * 201),
        body(user("hi"), id=7),
        body(),
        body(assistant("only me")),
        {"id": "chat-1", "messages": "nope"},
        body({"role": "user", "parts": [{"type": "text", "text": "no id"}]}),
        body({"id": "u1", "role": "user", "parts": "nope"}),
        body({"id": "u1", "role": "user", "parts": [{"type": "text", "text": 5}]}),
        body(user(None)),
        body(user("   ")),
        body(user("x" * 4001)),
    ],
)
def test_a_body_that_is_not_a_usable_chat_request_is_refused(broken):
    with pytest.raises(InvalidChatRequest):
        parse_chat_request(broken, OWNER)
