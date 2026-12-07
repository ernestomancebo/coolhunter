"""The Describer port backed by a vision model behind an OpenAI-compatible endpoint, via LangChain."""

import asyncio
import base64
import re
from typing import Any

import httpx
import openai
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.application.ports import Described
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import DescriberFailed

SYSTEM = "You are a fashion catalogue tagger. You write short, structured product descriptions that a shopper could type into a shopping search to find the same item."
USER = (
    "You will see one garment cut out of a street photo and placed on a plain grey background. "
    "Write the description as comma-separated parts in exactly this order: category, colour, fit, material. "
    "Example: bomber jacket, olive green, oversized, nylon. "
    "Category is the specific garment type in plain shopper words, not just the broad class (for example: bomber jacket, straight-leg jeans, ankle boots). "
    "Colour is the main colour, or the main colours. "
    "Fit is one natural fit word such as slim, regular, relaxed, oversized, cropped or high-waisted; omit the fit if you cannot tell it. "
    "Material is given only if it is clearly visible; omit the material unless you can see it, and never guess it. "
    "Omitted parts are dropped entirely: no empty slots and no word like unknown. Category and colour must always be present. "
    "Keep the whole description under 60 characters. "
    "Rules: Never mention a brand, logo or text unless it is clearly legible, and never invent one. Never mention the grey background, the photo, a person, or the cut-out. Never add a preamble, a label, quotation marks or markdown. "
    "If you cannot tell a detail, leave it out instead of guessing. If the image shows only a small fragment of a garment, set visibility to partial and describe only what is visible; if you cannot tell what it is, set visibility to unclear."
)
SCHEMA = {
    "title": "garment_description",
    "type": "object",
    "properties": {
        "visibility": {"type": "string", "enum": ["clear", "partial", "unclear"]},
        "description": {"type": "string", "maxLength": 200},
    },
    "required": ["visibility", "description"],
}

_ATTEMPTS = 3
_TRANSIENT = (
    httpx.TransportError,
    openai.APIConnectionError,
    openai.RateLimitError,
    openai.InternalServerError,
)
# A local model that timed out will not answer faster on a retry. Both are subclasses
# of the transient errors above, so they are excluded explicitly.
_TIMEOUTS = (httpx.TimeoutException, openai.APITimeoutError)


def is_transient(error: BaseException) -> bool:
    return isinstance(error, _TRANSIENT) and not isinstance(error, _TIMEOUTS)


_JPEG_MAGIC = b"\xff\xd8\xff"
_FENCE = re.compile(r"^\s*```\w*\s*$")


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class LangChainDescriber:
    """Describes a garment crop as `category, colour, fit, material`; `model_id` names the model."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout: float,
        chat: BaseChatModel | None = None,
    ) -> None:
        self.model_id = model
        self._chat = chat or ChatOpenAI(
            base_url=base_url,
            model=model,
            api_key=api_key or "not-needed",  # type: ignore[arg-type]
            timeout=timeout,
            max_retries=0,
            temperature=0,
        )

    async def describe(
        self, crop: bytes, max_chars: int, class_hint: str | None
    ) -> Described:
        # max_chars is part of the port; DescribeGarment cuts the text at a word boundary.
        messages = _messages(crop, class_hint)
        retrying = AsyncRetrying(
            retry=retry_if_exception(is_transient),
            stop=stop_after_attempt(_ATTEMPTS),
            wait=wait_exponential_jitter(multiplier=0.5, max=4),
            sleep=lambda seconds: _pause(seconds),
            reraise=True,
        )
        try:
            return await retrying(self._attempt, messages)
        except Exception as error:  # noqa: BLE001 - every failure is the same empty DescriberFailed
            raise to_upstream(error, DescriberFailed) from None

    async def _attempt(self, messages: list[Any]) -> Described:
        structured = self._chat.with_structured_output(SCHEMA, method="json_schema")
        try:
            answer = await structured.ainvoke(messages)
        except OutputParserException:
            answer = None
        if isinstance(answer, dict):
            text = str(answer.get("description", "")).strip()
            visibility = answer.get("visibility")
            if text and visibility in ("clear", "partial", "unclear"):
                return Described(text=text, visibility=visibility)
        raw = await self._chat.ainvoke(messages)
        return Described(text=_first_line(raw.content), visibility="partial")


def _messages(crop: bytes, class_hint: str | None) -> list[Any]:
    media = (
        "image/jpeg"
        if crop.startswith(_JPEG_MAGIC)
        else "image/png"  # PNG, and the default for anything unrecognised
    )
    url = f"data:{media};base64,{base64.b64encode(crop).decode()}"
    prompt = USER
    if class_hint is not None:
        prompt += (
            f' The detector labelled this item "{class_hint}"; the label may be wrong.'
            " Describe what you see, starting with the garment type."
        )
    return [
        SystemMessage(content=SYSTEM),
        HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        ),
    ]


def _first_line(content: Any) -> str:
    """The description in free text: no fences, no `Here it is:` preamble line."""
    text = content if isinstance(content, str) else ""
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not _FENCE.match(line)
    ]
    if len(lines) > 1 and lines[0].endswith(":"):
        lines = lines[1:]
    if not lines:
        raise ValueError("empty answer")
    return lines[0]
