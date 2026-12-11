import logfire
from coolhunter_api.entrypoints import telemetry
from coolhunter_api.platform.settings import Settings
from fastapi import FastAPI
from pydantic import SecretStr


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
    monkeypatch,
):
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ: dict[str, str] = {}

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ == {
        "LANGSMITH_TRACING": "true",
        "LANGSMITH_OTEL_ENABLED": "true",
        # OpenTelemetry only: nothing goes to LangSmith itself
        "LANGSMITH_OTEL_ONLY": "true",
        # the chat text and the profile stay out of the spans
        "LANGSMITH_HIDE_INPUTS": "true",
        "LANGSMITH_HIDE_OUTPUTS": "true",
    }


def test_a_choice_already_in_the_environment_is_kept(monkeypatch):
    monkeypatch.setattr(logfire, "configure", lambda **kw: None)
    monkeypatch.setattr(logfire, "instrument_fastapi", lambda app, **kw: None)
    environ = {"LANGSMITH_HIDE_INPUTS": "false"}

    telemetry.instrument(
        FastAPI(), Settings(_env_file=None, logfire_token=None), environ=environ
    )

    assert environ["LANGSMITH_HIDE_INPUTS"] == "false"
