"""LangChainPersonDescriber: prompt, structured list, one retry on bad JSON, retries, failures."""

import asyncio
import base64

import httpx
import openai
import pytest
from coolhunter_api.application.ports import PersonDescriber
from coolhunter_api.domain.garment import CLASS_NAMES, PersonGarment
from coolhunter_api.infrastructure import person_describer as module
from coolhunter_api.infrastructure.person_describer import (
    SCHEMA,
    SYSTEM,
    USER,
    LangChainPersonDescriber,
)
from coolhunter_api.platform.errors import DescriberFailed
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import RunnableLambda
from pydantic import Field

CROP = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


class FakeChat(BaseChatModel):
    """Scripted chat: `structured` outcomes feed with_structured_output."""

    structured: list = Field(default_factory=list)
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
        raise AssertionError("the person describer never asks for free text")


def make(structured=()):
    chat = FakeChat(structured=list(structured), seen=[], schemas=[])
    describer = LangChainPersonDescriber(
        base_url="http://127.0.0.1:11434/v1",
        model="gemma3:12b",
        api_key=None,
        timeout=5.0,
        chat=chat,
    )
    return describer, chat


def describe(describer, max_chars=60):
    return asyncio.run(describer.describe(CROP, max_chars))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []

    async def pause(seconds):
        slept.append(seconds)

    monkeypatch.setattr(module, "_pause", pause)
    return slept


def item(class_name="top", description="tee, white", visibility="clear"):
    return {"class": class_name, "description": description, "visibility": visibility}


def test_implements_the_port():
    describer, _ = make()
    assert isinstance(describer, PersonDescriber)
    assert describer.model_id == "gemma3:12b"


def test_structured_list_maps_to_person_garments():
    describer, chat = make(
        structured=[
            {
                "garments": [
                    item(),
                    item("pants", " straight jeans, blue ", "partial"),
                ]
            }
        ]
    )
    assert describe(describer) == (
        PersonGarment(class_name="top", text="tee, white", visibility="clear"),
        PersonGarment(
            class_name="pants", text="straight jeans, blue", visibility="partial"
        ),
    )
    assert chat.schemas == [(SCHEMA, {"method": "json_schema"})]
    assert chat.seen[0][0].content == SYSTEM


def test_an_empty_list_is_a_valid_answer():
    describer, _ = make(structured=[{"garments": []}])
    assert describe(describer) == ()


def test_bad_items_are_dropped_alone():
    describer, _ = make(
        structured=[
            {
                "garments": [
                    item("watch", "steel watch"),
                    item(visibility="maybe"),
                    item(description="  "),
                    "not an item",
                    item("bag", "tote bag, black"),
                ]
            }
        ]
    )
    assert describe(describer) == (
        PersonGarment(class_name="bag", text="tote bag, black", visibility="clear"),
    )


def test_bad_json_is_retried_once():
    describer, chat = make(
        structured=[OutputParserException("bad"), {"garments": [item()]}]
    )
    assert len(describe(describer)) == 1
    assert len(chat.seen) == 2


def test_an_answer_that_is_not_a_list_is_retried_once():
    describer, chat = make(structured=[{"items": []}, {"garments": [item()]}])
    assert len(describe(describer)) == 1
    assert len(chat.seen) == 2


def test_bad_json_twice_fails_as_describer_failed():
    describer, chat = make(structured=[OutputParserException("bad"), "not a dict"])
    with pytest.raises(DescriberFailed) as caught:
        describe(describer)
    assert len(chat.seen) == 2
    assert str(caught.value) == ""
    assert caught.value.__cause__ is None


def _response(status):
    return httpx.Response(status, request=httpx.Request("POST", "http://x"))


def test_transient_errors_retry_then_fail(no_sleep):
    request = httpx.Request("POST", "http://x")
    describer, chat = make(
        structured=[
            httpx.ConnectError("boom"),
            openai.APIConnectionError(request=request),
            openai.InternalServerError("boom", response=_response(500), body=None),
        ]
    )
    with pytest.raises(DescriberFailed):
        describe(describer)
    assert len(chat.seen) == 3
    assert len(no_sleep) == 2


def test_transient_error_then_success_recovers():
    describer, _ = make(
        structured=[httpx.ConnectError("refused"), {"garments": [item()]}]
    )
    assert len(describe(describer)) == 1


def test_a_timeout_is_not_retried(no_sleep):
    timeout = openai.APITimeoutError(request=httpx.Request("POST", "http://x"))
    describer, chat = make(structured=[timeout, {"garments": [item()]}])
    with pytest.raises(DescriberFailed):
        describe(describer)
    assert len(chat.seen) == 1
    assert no_sleep == []


def test_error_message_has_no_detail():
    describer, _ = make(structured=[RuntimeError("secret http://key@host/token")])
    with pytest.raises(DescriberFailed) as caught:
        describe(describer)
    assert str(caught.value) == ""
    assert caught.value.__suppress_context__


def test_the_image_is_a_png_data_url():
    describer, chat = make(structured=[{"garments": []}])
    describe(describer)
    part = next(p for p in chat.seen[0][-1].content if p["type"] == "image_url")
    assert part["image_url"]["url"] == (
        f"data:image/png;base64,{base64.b64encode(CROP).decode()}"
    )


def user_text(chat):
    human = chat.seen[0][-1]
    return next(p["text"] for p in human.content if p["type"] == "text")


def test_prompt_asks_for_the_owner_format_with_the_configured_limit():
    describer, chat = make(structured=[{"garments": []}])
    describe(describer, max_chars=45)
    text = user_text(chat).lower()
    assert text == USER.format(max_chars=45).lower()
    assert "under 45 characters" in text
    assert "category, colour, fit, material" in text
    assert "bomber jacket, olive green, oversized, nylon" in text
    assert "omit the fit if you cannot tell" in text
    assert "never guess" in text
    assert "category and colour must always be present" in text
    assert "this one person" in text
    assert "ignore other people" in text
    assert "never list an item you cannot see" in text
    assert all(name in text for name in CLASS_NAMES)


def test_schema_lists_the_twelve_classes_and_visibility():
    items = SCHEMA["properties"]["garments"]["items"]["properties"]
    assert items["class"]["enum"] == list(CLASS_NAMES)
    assert items["visibility"]["enum"] == ["clear", "partial", "unclear"]
