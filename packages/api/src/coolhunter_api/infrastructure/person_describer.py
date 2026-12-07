"""The PersonDescriber port: one vision-model call lists one person's garments, via LangChain.

The image is a person crop with a face and real background, so the endpoint must be on
this machine (ADR 0006); the entrypoint refuses to start otherwise.
"""

import asyncio
import base64
from typing import Any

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

from coolhunter_api.domain.garment import CLASS_NAMES, PersonGarment
from coolhunter_api.infrastructure.describer import is_transient
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import DescriberFailed

SYSTEM = "You are a fashion catalogue tagger. You write short, structured product descriptions that a shopper could type into a shopping search to find the same item."
USER = (
    "You will see one person from a street photo, with their real surroundings. "
    "List every garment and accessory this ONE person is wearing or carrying that you can see; "
    "ignore other people, even when part of them is in the picture, and ignore background objects. "
    "For each item give a class, a description and a visibility. "
    "Class is one of: " + ", ".join(CLASS_NAMES) + ". "
    "outer = jacket, coat, blazer, cardigan, or a sweater worn as the outer layer; "
    "top = shirt, tee, blouse, or a sweater under an outer layer; "
    "footwear = shoes or boots; bag = handbag, backpack or tote. "
    "Write the description as comma-separated parts in exactly this order: category, colour, fit, material. "
    "Example: bomber jacket, olive green, oversized, nylon. "
    "Category is the specific garment type in plain shopper words, not just the broad class (for example: bomber jacket, straight-leg jeans, ankle boots). "
    "Colour is the main colour, or the main colours. "
    "Fit is one natural fit word such as slim, regular, relaxed, oversized, cropped or high-waisted; omit the fit if you cannot tell it. "
    "Material is given only if it is clearly visible; omit the material unless you can see it, and never guess it. "
    "Omitted parts are dropped entirely: no empty slots and no word like unknown. Category and colour must always be present. "
    "Keep each description under {max_chars} characters. "
    "Visibility is clear if most of the item is visible, partial if only part of it is visible, and unclear if you cannot tell what it is. "
    "Rules: Never mention a brand, logo or text unless it is clearly legible, and never invent one. Never mention the background, the photo or the person. "
    "Never add a preamble, a label, quotation marks or markdown inside a description. "
    "If you cannot tell a detail, leave it out instead of guessing. "
    "List each item once. Never list an item you cannot see, such as shoes when the feet are outside the picture."
)
SCHEMA = {
    "title": "person_garments",
    "type": "object",
    "properties": {
        "garments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "class": {"type": "string", "enum": list(CLASS_NAMES)},
                    "description": {"type": "string", "maxLength": 200},
                    "visibility": {
                        "type": "string",
                        "enum": ["clear", "partial", "unclear"],
                    },
                },
                "required": ["class", "description", "visibility"],
            },
        }
    },
    "required": ["garments"],
}

_ATTEMPTS = 3
# A malformed answer is asked for once more; the second malformed one fails the call.
_ANSWER_ATTEMPTS = 2
_VISIBILITY = ("clear", "partial", "unclear")


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class LangChainPersonDescriber:
    """Lists one person's garments as `category, colour, fit, material`; `model_id` names the model."""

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
        self, person_crop: bytes, max_chars: int
    ) -> tuple[PersonGarment, ...]:
        # The prompt asks for max_chars; DescribePeople still cuts each text at a word boundary.
        messages = _messages(person_crop, max_chars)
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

    async def _attempt(self, messages: list[Any]) -> tuple[PersonGarment, ...]:
        structured = self._chat.with_structured_output(SCHEMA, method="json_schema")
        for _ in range(_ANSWER_ATTEMPTS):
            try:
                answer = await structured.ainvoke(messages)
            except OutputParserException:
                continue
            garments = _garments(answer)
            if garments is not None:
                return garments
        raise ValueError("no readable garment list")


def _garments(answer: Any) -> tuple[PersonGarment, ...] | None:
    """The listed garments, or None when the answer is not a garment list at all.

    An item with a class outside ours, a bad visibility or no text is dropped alone.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("garments"), list):
        return None
    garments: list[PersonGarment] = []
    for item in answer["garments"]:
        if not isinstance(item, dict):
            continue
        class_name = item.get("class")
        text = item.get("description")
        visibility = item.get("visibility")
        if (
            class_name in CLASS_NAMES
            and visibility in _VISIBILITY
            and isinstance(text, str)
            and text.strip()
        ):
            garments.append(
                PersonGarment(
                    class_name=class_name, text=text.strip(), visibility=visibility
                )
            )
    return tuple(garments)


def _messages(person_crop: bytes, max_chars: int) -> list[Any]:
    # PillowPersonCropper always writes PNG.
    url = f"data:image/png;base64,{base64.b64encode(person_crop).decode()}"
    return [
        SystemMessage(content=SYSTEM),
        HumanMessage(
            content=[
                {"type": "text", "text": USER.format(max_chars=max_chars)},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        ),
    ]
