import asyncio
import json
import logging

import httpx
import pytest
from coolhunter_api.infrastructure.gateway_llm import (
    MAX_TOKENS,
    OIDC_TOKEN_ENV,
    ZERO_DATA_RETENTION,
    GatewayChats,
    GatewayNotConfigured,
)
from coolhunter_api.platform.settings import Settings

URL = "https://ai-gateway.vercel.sh/v1"
MODEL = "openai/gpt-4.1-mini"
KEY = "gw-test-key-123"
TOKEN = "oidc.header.payload"


def completion(content: str = "hello", cost: float | None = None) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "total_tokens": 2,
            **({} if cost is None else {"cost": cost}),
        },
    }


class Wire:
    """An httpx transport that records each request and answers one completion."""

    def __init__(self, content: str = "hello", cost: float | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.content = content
        self.cost = cost

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=completion(self.content, self.cost))

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))

    def body(self, n: int = -1) -> dict:
        return json.loads(self.requests[n].content)


def chats(wire: Wire | None = None, **kwargs) -> GatewayChats:
    kwargs.setdefault("api_key", KEY)
    return GatewayChats(
        base_url=URL,
        model=MODEL,
        timeout=kwargs.pop("timeout", 7),
        http_async_client=wire.client() if wire else None,
        **kwargs,
    )


def test_the_model_points_at_the_gateway_with_the_settings_model():
    chat = chats()()

    assert chat.openai_api_base == URL
    assert chat.model_name == MODEL
    assert chat.openai_api_key.get_secret_value() == KEY
    assert chat.max_tokens == MAX_TOKENS
    assert chat.temperature == 0
    assert chat.max_retries == 0
    assert chat.request_timeout == 7


def test_every_request_asks_for_zero_data_retention():
    assert ZERO_DATA_RETENTION == {
        "providerOptions": {"gateway": {"zeroDataRetention": True}}
    }
    wire = Wire()
    chat = chats(wire)()

    asyncio.run(chat.ainvoke("hi"))
    asyncio.run(chat.ainvoke("again"))

    assert len(wire.requests) == 2
    for n in range(2):
        assert wire.body(n)["providerOptions"] == {
            "gateway": {"zeroDataRetention": True}
        }


def test_the_request_goes_to_chat_completions_with_a_bearer_key():
    wire = Wire()

    asyncio.run(chats(wire)().ainvoke("hi"))

    (request,) = wire.requests
    assert str(request.url) == f"{URL}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert wire.body()["model"] == MODEL
    assert wire.body()["max_completion_tokens"] == MAX_TOKENS


def test_without_a_key_the_oidc_token_authenticates():
    wire = Wire()
    gateway = chats(wire, api_key=None, environ={OIDC_TOKEN_ENV: TOKEN})

    asyncio.run(gateway().ainvoke("hi"))

    assert wire.requests[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_inside_a_request_its_oidc_token_authenticates():
    from coolhunter_api.infrastructure.vercel_oidc import request_oidc_token

    wire = Wire()
    gateway = chats(wire, api_key=None, environ={OIDC_TOKEN_ENV: TOKEN})

    with request_oidc_token("request-token"):
        asyncio.run(gateway().ainvoke("hi"))

    assert wire.requests[0].headers["authorization"] == "Bearer request-token"


def test_the_api_key_wins_over_the_oidc_token():
    wire = Wire()
    gateway = chats(wire, environ={OIDC_TOKEN_ENV: TOKEN})

    asyncio.run(gateway().ainvoke("hi"))

    assert wire.requests[0].headers["authorization"] == f"Bearer {KEY}"


def test_a_rotated_oidc_token_is_used_on_the_next_call():
    tokens = iter(["first-token", "first-token", "second-token"])
    gateway = chats(api_key=None, token_source=lambda: next(tokens))

    one, same, rotated = gateway(), gateway(), gateway()

    assert one is same
    assert rotated is not one
    assert rotated.openai_api_key.get_secret_value() == "second-token"


def test_no_key_and_no_token_fails_at_build_time_with_a_clear_error():
    with pytest.raises(GatewayNotConfigured) as raised:
        chats(api_key=None, environ={})

    assert "AI_GATEWAY_API_KEY" in str(raised.value)
    assert OIDC_TOKEN_ENV in str(raised.value)


def test_a_token_source_that_runs_dry_fails_at_call_time():
    gateway = chats(api_key=None, token_source=lambda: None)

    with pytest.raises(GatewayNotConfigured):
        gateway()


def test_a_blank_oidc_token_counts_as_missing():
    with pytest.raises(GatewayNotConfigured):
        chats(api_key=None, environ={OIDC_TOKEN_ENV: "  \n"})


def test_the_error_never_carries_a_credential():
    gateway = chats(api_key=None, token_source=lambda: None)

    with pytest.raises(GatewayNotConfigured) as raised:
        gateway()

    assert KEY not in str(raised.value) and TOKEN not in str(raised.value)


def test_built_from_settings(clean_env):
    clean_env.delenv("AI_GATEWAY_API_KEY", raising=False)
    clean_env.setenv("COOLHUNTER_AI_GATEWAY_API_KEY", KEY)
    clean_env.setenv("COOLHUNTER_SHOPPER_MODEL", "openai/gpt-4.1-nano")
    clean_env.setenv("COOLHUNTER_CHAT_TIMEOUT_SECONDS", "12")
    settings = Settings(_env_file=None)

    chat = GatewayChats.from_settings(settings)()

    assert chat.openai_api_base == URL
    assert chat.model_name == "openai/gpt-4.1-nano"
    assert chat.openai_api_key.get_secret_value() == KEY
    assert chat.request_timeout == 12
    assert chat.extra_body == ZERO_DATA_RETENTION


def test_from_settings_without_any_credential_fails(clean_env):
    clean_env.delenv("AI_GATEWAY_API_KEY", raising=False)
    clean_env.delenv(OIDC_TOKEN_ENV, raising=False)

    with pytest.raises(GatewayNotConfigured):
        GatewayChats.from_settings(Settings(_env_file=None))


def test_nothing_of_the_prompt_or_key_is_logged(caplog):
    wire = Wire()
    secret_prompt = "my chest is 101 cm and I live at Elm street"

    with caplog.at_level(logging.DEBUG):
        asyncio.run(chats(wire)().ainvoke(secret_prompt))

    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "101 cm" not in logged
    assert KEY not in logged


def test_the_container_factories_build_the_shopper_adapters(clean_env):
    from coolhunter_api.application.ports import IntentReader, Stylist
    from coolhunter_api.infrastructure import container

    clean_env.setenv("COOLHUNTER_AI_GATEWAY_API_KEY", KEY)
    settings = Settings(_env_file=None)

    chats = container.gateway_chats(settings)

    assert isinstance(container.gateway_intent_reader(settings, chats), IntentReader)
    assert isinstance(container.gateway_stylist(settings, chats), Stylist)


def test_each_reply_adds_the_gateway_cost_to_the_turn():
    from coolhunter_api.infrastructure import turn_cost

    chat = chats(Wire(cost=0.002))()

    async def two_calls():
        with turn_cost.counting() as total:
            await chat.ainvoke("hi")
            await chat.ainvoke("again")
            return total()

    assert asyncio.run(two_calls()) == 0.004


FALLBACK = "openai/gpt-6-luna"


class FailingPrimary(Wire):
    """Answers 500 to the primary model and a completion to any other."""

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if json.loads(request.content)["model"] == MODEL:
                return httpx.Response(500, json={"error": {"message": "down"}})
            return httpx.Response(200, json=completion(self.content))

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def test_by_default_deepseek_answers_and_luna_is_the_fallback(clean_env):
    clean_env.setenv("COOLHUNTER_AI_GATEWAY_API_KEY", KEY)
    settings = Settings(_env_file=None)

    gateway = GatewayChats.from_settings(settings)

    assert gateway.model == "deepseek/deepseek-v4.1-flash"
    assert gateway.fallback_model == FALLBACK


def test_a_failed_call_is_made_again_on_the_fallback_model():
    wire = FailingPrimary(content="from the fallback")

    reply = asyncio.run(chats(wire, fallback_model=FALLBACK)().ainvoke("hi"))

    assert reply.content == "from the fallback"
    assert [wire.body(n)["model"] for n in range(2)] == [MODEL, FALLBACK]
    # the fallback is asked the same way: zero data retention, the same cap
    assert wire.body(1)["providerOptions"] == ZERO_DATA_RETENTION["providerOptions"]
    assert wire.body(1)["max_completion_tokens"] == MAX_TOKENS


def test_structured_output_falls_back_too():
    from pydantic import BaseModel

    class Answer(BaseModel):
        text: str

    wire = FailingPrimary(content='{"text": "fine"}')
    structured = chats(wire, fallback_model=FALLBACK)().with_structured_output(
        Answer, method="json_schema", strict=True, include_raw=True
    )

    out = asyncio.run(structured.ainvoke("hi"))

    assert out["parsed"] == Answer(text="fine")
    assert wire.body(1)["model"] == FALLBACK


def test_the_primary_gives_up_early_so_the_fallback_has_the_whole_deadline():
    chat = chats(fallback_model=FALLBACK, timeout=45, primary_timeout=15)()

    assert chat.runnable.request_timeout == 15
    assert chat.fallbacks[0].request_timeout == 45
    # a primary timeout longer than the deadline is cut to it
    longer = chats(fallback_model=FALLBACK, timeout=10, primary_timeout=15)()
    assert longer.runnable.request_timeout == 10


def test_an_empty_fallback_setting_turns_the_fallback_off(clean_env):
    clean_env.setenv("COOLHUNTER_AI_GATEWAY_API_KEY", KEY)
    clean_env.setenv("COOLHUNTER_SHOPPER_FALLBACK_MODEL", "")
    clean_env.setenv("COOLHUNTER_SHOPPER_MODEL", MODEL)
    wire = FailingPrimary()

    gateway = GatewayChats.from_settings(
        Settings(_env_file=None), http_async_client=wire.client()
    )

    assert gateway.fallback_model is None
    with pytest.raises(Exception, match="down"):
        asyncio.run(gateway().ainvoke("hi"))


def test_the_turn_notes_the_fallback_when_it_answers():
    from coolhunter_api.infrastructure import turn_cost

    class NamedFailingPrimary(FailingPrimary):
        def client(self) -> httpx.AsyncClient:
            def handle(request: httpx.Request) -> httpx.Response:
                self.requests.append(request)
                model = json.loads(request.content)["model"]
                if model == MODEL:
                    return httpx.Response(500, json={"error": {"message": "down"}})
                # the Gateway names the model that answered
                return httpx.Response(200, json={**completion(), "model": model})

            return httpx.AsyncClient(transport=httpx.MockTransport(handle))

    chat = chats(NamedFailingPrimary(), fallback_model=FALLBACK)()

    async def turn():
        with turn_cost.noting_models() as answered:
            await chat.ainvoke("hi")
            return answered()

    assert asyncio.run(turn()) == (FALLBACK,)
