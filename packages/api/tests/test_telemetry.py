import langsmith
import logfire
import pytest
from coolhunter_api.entrypoints import telemetry
from coolhunter_api.platform.settings import Settings
from fastapi import FastAPI
from pydantic import SecretStr


class _Client:
    def __init__(self, **kwargs):
        self.hide_outputs = kwargs.get("hide_outputs")


@pytest.fixture(autouse=True)
def clients(monkeypatch):
    """The LangSmith clients `instrument` configures, without touching the global one."""
    made: list[_Client] = []

    def configure(client=None, **_):
        made.append(client)

    monkeypatch.setattr(langsmith, "Client", _Client)
    monkeypatch.setattr(langsmith, "configure", configure)
    return made


def test_instrument_sends_only_with_a_credential_and_skips_the_health_check(
    monkeypatch,
):
    calls = {}
    monkeypatch.setattr(logfire, "configure", lambda **kw: calls.update(configure=kw))
    monkeypatch.setattr(
        logfire,
        "instrument_fastapi",
        lambda app, **kw: calls.update(fastapi=(app, kw)),
    )
    app = FastAPI()

    telemetry.instrument(app, Settings(_env_file=None, logfire_token=None), environ={})

    configure = calls["configure"]
    # no token in Settings: the SDK falls back to the .logfire/ file
    assert configure["token"] is None
    assert configure["send_to_logfire"] == "if-token-present"
    assert configure["service_name"] == "coolhunter-shopper-api"
    assert configure["environment"] == "local"
    assert configure["console"] is False
    instrumented, options = calls["fastapi"]
    assert instrumented is app
    assert options["excluded_urls"] == "/healthz"
    # no request or response headers: the Clerk token and the OIDC token ride on them
    assert not options.get("capture_headers")


def test_instrument_names_the_vercel_environment(monkeypatch):
    calls = {}
    monkeypatch.setattr(logfire, "configure", lambda **kw: calls.update(kw))
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)

    telemetry.instrument(
        FastAPI(),
        Settings(_env_file=None, logfire_token=None),
        environ={"VERCEL_ENV": "preview"},
    )

    assert calls["environment"] == "preview"


def test_instrument_sends_with_the_token_settings_read(monkeypatch):
    calls = {}
    monkeypatch.setattr(logfire, "configure", lambda **kw: calls.update(kw))
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    settings = Settings(_env_file=None, logfire_token=SecretStr("pylf_v1_us_example"))

    telemetry.instrument(FastAPI(), settings, environ={})

    assert calls["token"] == "pylf_v1_us_example"


def test_instrument_sends_langchain_spans_through_logfire_with_content_hidden(
    monkeypatch, clients
):
    # a deployed host: Vercel names its environment
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ: dict[str, str] = {"VERCEL_ENV": "preview"}

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ == {
        "VERCEL_ENV": "preview",
        "LANGSMITH_TRACING": "true",
        "LANGSMITH_OTEL_ENABLED": "true",
        # OpenTelemetry only: nothing goes to LangSmith itself
        "LANGSMITH_OTEL_ONLY": "true",
        # the chat text and the profile stay out of the spans; the outputs are
        # hidden by a function that keeps the token counts, not by the flag
        "LANGSMITH_HIDE_INPUTS": "true",
    }
    assert len(clients) == 1
    assert clients[0].hide_outputs is telemetry.keep_token_counts


def test_a_developers_machine_puts_the_whole_chat_in_the_spans(monkeypatch):
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ: dict[str, str] = {}

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ["LANGSMITH_HIDE_INPUTS"] == "false"
    assert environ["LANGSMITH_HIDE_OUTPUTS"] == "false"


@pytest.mark.parametrize(
    "environ",
    [
        {"VERCEL_ENV": "production"},
        {"VERCEL_ENV": "preview"},
        {"VERCEL": "1"},
        {"VERCEL": "1", "VERCEL_ENV": "local"},
    ],
)
def test_a_deployed_host_never_puts_the_chat_in_the_spans(
    monkeypatch, environ, clients
):
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ = dict(environ)

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ["LANGSMITH_HIDE_INPUTS"] == "true"
    assert environ.get("LANGSMITH_HIDE_OUTPUTS") != "false"
    assert clients[0].hide_outputs is telemetry.keep_token_counts


def test_a_choice_already_in_the_environment_is_kept(monkeypatch):
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ = {"LANGSMITH_HIDE_INPUTS": "false"}

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ["LANGSMITH_HIDE_INPUTS"] == "false"


def _request(path):
    from starlette.requests import Request

    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


def test_products_spans_drop_the_ids_and_the_country():
    attributes = {
        "values": {"ids": "gid://shopify/p/test-1", "country": "US", "user": "u"},
        "errors": [],
    }

    mapped = telemetry.request_attributes(_request("/v1/products"), attributes)

    assert mapped == {"values": {"user": "u"}, "errors": []}
    # the attributes logfire passes are left as they were
    assert attributes["values"]["ids"] == "gid://shopify/p/test-1"


def test_products_validation_errors_drop_the_input_they_echo():
    attributes = {
        "values": {},
        "errors": [{"loc": ["query", "ids"], "msg": "too long", "input": "x" * 9000}],
    }

    mapped = telemetry.request_attributes(_request("/v1/products"), attributes)

    assert mapped["errors"] == [{"loc": ["query", "ids"], "msg": "too long"}]


def test_other_routes_keep_their_attributes():
    attributes = {"values": {"conversation_id": "c1", "country": "US"}, "errors": []}

    assert telemetry.request_attributes(_request("/v1/chat"), attributes) == attributes


def test_instrument_passes_the_attributes_mapper(monkeypatch):
    calls = {}
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(
        logfire, "instrument_fastapi", lambda app, **kw: calls.update(kw)
    )

    telemetry.instrument(FastAPI(), Settings(_env_file=None, logfire_token=None), {})

    assert calls["request_attributes_mapper"] is telemetry.request_attributes


def test_a_deployed_host_hides_the_outputs_but_keeps_the_token_counts():
    outputs = {
        "generations": [
            [
                {
                    "text": "Your size is medium, jane@x.com",
                    "message": {
                        "kwargs": {
                            "content": "secret",
                            "usage_metadata": {
                                "input_tokens": 1982,
                                "output_tokens": 221,
                                "total_tokens": 2203,
                                "input_token_details": {"cache_read": 1792},
                                "note": "text is dropped",
                            },
                        }
                    },
                }
            ]
        ],
        "llm_output": {"model_name": "x"},
    }

    kept = telemetry.keep_token_counts(outputs)

    assert kept == {
        "usage_metadata": {
            "input_tokens": 1982,
            "output_tokens": 221,
            "total_tokens": 2203,
            "input_token_details": {"cache_read": 1792},
        }
    }
    assert "secret" not in str(kept) and "jane" not in str(kept)


@pytest.mark.parametrize("outputs", [{}, None, {"output": "text only"}, [], "x"])
def test_outputs_without_usage_are_hidden_entirely(outputs):
    assert telemetry.keep_token_counts(outputs) == {}
