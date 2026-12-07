"""LangChainDescriber: prompts, structured output, fallback and retries, on an injected fake chat model."""

import asyncio
import base64
import warnings

import httpx
import openai
import pytest
from coolhunter_api.infrastructure import describer as module
from coolhunter_api.infrastructure.describer import (
    SCHEMA,
    SYSTEM,
    USER,
    LangChainDescriber,
)
from coolhunter_api.platform.errors import DescriberFailed
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8


class FakeChat(BaseChatModel):
    """Scripted chat: `structured` outcomes feed with_structured_output, `raw` texts feed plain calls."""

    structured: list = Field(default_factory=list)
    raw: list = Field(default_factory=list)
    seen: list = Field(default_factory=list)
    schemas: list = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake"

    def with_structured_output(self, schema, **kwargs):
        self.schemas.append((schema, kwargs))

        def run(messages):
            self.seen.append(messages)
            outcome = self.structured.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return RunnableLambda(run)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        outcome = self.raw.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return ChatResult(generations=[ChatGeneration(message=AIMessage(outcome))])


def make(structured=(), raw=()):
    chat = FakeChat(structured=list(structured), raw=list(raw), seen=[], schemas=[])
    describer = LangChainDescriber(
        base_url="http://127.0.0.1:11434/v1",
        model="gemma3:12b",
        api_key=None,
        timeout=5.0,
        chat=chat,
    )
    return describer, chat


def describe(describer, crop=PNG, hint=None, max_chars=60):
    return asyncio.run(describer.describe(crop, max_chars, hint))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []

    async def pause(seconds):
        slept.append(seconds)

    monkeypatch.setattr(module, "_pause", pause)
    return slept


def user_text(chat):
    human = chat.seen[0][-1]
    return next(p["text"] for p in human.content if p["type"] == "text")


def test_structured_answer_maps_to_described():
    describer, chat = make(
        structured=[{"visibility": "clear", "description": "denim jacket"}]
    )
    result = describe(describer)
    assert (result.text, result.visibility) == ("denim jacket", "clear")
    assert describer.model_id == "gemma3:12b"
    assert chat.schemas == [(SCHEMA, {"method": "json_schema"})]
    assert chat.seen[0][0].content == SYSTEM


def test_hint_absent_sends_no_label():
    describer, chat = make(structured=[{"visibility": "clear", "description": "x"}])
    describe(describer)
    assert user_text(chat) == USER


def test_hint_present_appends_the_label_sentence():
    describer, chat = make(structured=[{"visibility": "clear", "description": "x"}])
    describe(describer, hint="dress")
    assert user_text(chat) == USER + (
        ' The detector labelled this item "dress"; the label may be wrong.'
        " Describe what you see, starting with the garment type."
    )


@pytest.mark.parametrize(
    ("crop", "media"),
    [(PNG, "image/png"), (JPEG, "image/jpeg"), (b"junk", "image/png")],
)
def test_image_is_a_data_url_png_or_jpeg(crop, media):
    describer, chat = make(structured=[{"visibility": "clear", "description": "x"}])
    describe(describer, crop=crop)
    part = next(p for p in chat.seen[0][-1].content if p["type"] == "image_url")
    encoded = base64.b64encode(crop).decode()
    assert part["image_url"]["url"] == f"data:{media};base64,{encoded}"


def test_preamble_and_fences_are_stripped_in_fallback():
    raw = "Here is the description:\n```\n\nblue denim jacket, two pockets\n```"
    describer, _ = make(structured=[OutputParserException("bad")], raw=[raw])
    assert describe(describer).text == "blue denim jacket, two pockets"


def test_fallback_is_marked_partial():
    describer, _ = make(structured=["not a dict"], raw=["red scarf"])
    result = describe(describer)
    assert (result.text, result.visibility) == ("red scarf", "partial")


def test_transient_errors_retry_then_fail_as_describer_failed(no_sleep):
    request = httpx.Request("POST", "http://x")
    describer, chat = make(
        structured=[
            httpx.ConnectError("boom"),
            openai.APIConnectionError(request=request),
        ]
        + [openai.RateLimitError("slow down", response=_response(429), body=None)]
    )
    with pytest.raises(DescriberFailed) as caught:
        describe(describer)
    assert len(chat.seen) == 3
    assert len(no_sleep) == 2
    assert caught.value.__cause__ is None


def _response(status):
    return httpx.Response(status, request=httpx.Request("POST", "http://x"))


def test_transient_error_then_success_recovers():
    describer, _ = make(
        structured=[
            httpx.ConnectError("refused"),
            {"visibility": "clear", "description": "scarf"},
        ]
    )
    assert describe(describer).text == "scarf"


def test_server_error_is_retried():
    error = openai.InternalServerError("boom", response=_response(500), body=None)
    describer, chat = make(
        structured=[error, {"visibility": "clear", "description": "scarf"}]
    )
    assert describe(describer).text == "scarf"
    assert len(chat.seen) == 2


@pytest.mark.parametrize(
    "timeout",
    [
        openai.APITimeoutError(request=httpx.Request("POST", "http://x")),
        httpx.ReadTimeout("slow"),
        httpx.ConnectTimeout("slow"),
    ],
)
def test_a_timeout_is_not_retried(timeout, no_sleep):
    describer, chat = make(
        structured=[timeout, {"visibility": "clear", "description": "x"}]
    )
    with pytest.raises(DescriberFailed):
        describe(describer)
    assert len(chat.seen) == 1
    assert no_sleep == []


def test_long_answers_are_not_clipped_here():
    long = "navy wool coat " * 20
    describer, _ = make(structured=[{"visibility": "clear", "description": long}])
    assert describe(describer, max_chars=20).text == long.strip()


def test_fallback_text_is_not_clipped_here():
    describer, _ = make(structured=[OutputParserException("bad")], raw=["a" * 300])
    assert describe(describer, max_chars=20).text == "a" * 300


def test_permanent_error_does_not_retry():
    describer, chat = make(structured=[ValueError("bad"), ValueError("bad")])
    with pytest.raises(DescriberFailed):
        describe(describer)
    assert len(chat.seen) == 1


def test_error_message_has_no_detail():
    describer, _ = make(structured=[RuntimeError("secret http://key@host/token")])
    with pytest.raises(DescriberFailed) as caught:
        describe(describer)
    assert str(caught.value) == ""
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_retry_emits_no_deprecation_warning():
    request = httpx.Request("POST", "http://127.0.0.1:11434/v1/chat/completions")
    describer, _ = make(
        structured=[
            openai.APIConnectionError(request=request),
            {"visibility": "clear", "description": "x"},
        ]
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert describe(describer).text == "x"


def test_prompt_asks_for_category_colour_fit_material_in_order():
    text = USER.lower()
    positions = [text.index(w) for w in ("category", "colour", "fit", "material")]
    assert positions == sorted(positions)
    assert "category, colour, fit, material" in text
    assert "bomber jacket, olive green, oversized, nylon" in text


def test_prompt_states_the_omission_and_never_rules():
    text = USER.lower()
    assert "omit the fit if you cannot tell" in text
    assert "never guess" in text
    assert "no empty slots" in text
    assert "category and colour must always be present" in text
    assert "under 60 characters" in text
    assert "never mention the grey background" in text
    assert "legible" in text
    assert "visibility to partial" in text
    assert "180" not in text
