"""Send the shopper's request spans to Logfire (project mancebo/coolhunter).

Only with a write credential: the token Settings reads (COOLHUNTER_LOGFIRE_TOKEN,
else LOGFIRE_TOKEN), else the git-ignored .logfire/ file `logfire init use` writes. Without one nothing is sent
and nothing fails. Spans carry the route, method and status: no request or
response bodies and no headers (the Clerk session token and the Vercel OIDC token
travel in headers), and the health check is left out.

The agents' spans come along. LangChain and LangGraph (the Router, the Stylist,
the graph's nodes) export through LangSmith's OpenTelemetry mode into the same
provider, never to LangSmith itself; their inputs and outputs (the chat text and
the profile) are hidden unless LANGSMITH_HIDE_INPUTS / LANGSMITH_HIDE_OUTPUTS say
"false". Each turn is one `invoke_agent` span (shopper_graph) and each decision
model call one span (gateway_decisions). Each request span carries the
correlation.id the web app sent (correlation). GET /v1/products spans leave out
its `ids` and `country` arguments (request_attributes).

On a developer's machine (no VERCEL, VERCEL_ENV absent or "local") the whole chat is
in the spans: that is the person's own conversation, for debugging. Anywhere else
the content stays hidden, and the turn span carries the prompt's name and version
(coolhunter.prompt.name and .version, also on every LangChain span as metadata),
which is what a trace needs to say which prompt answered.
"""

import os
from collections.abc import MutableMapping
from typing import Any

import logfire
from fastapi import FastAPI
from starlette.requests import HTTPConnection

from coolhunter_api.platform.settings import Settings

# the web app reports as its own service; X-Correlation-Id joins the two
SERVICE = "coolhunter-shopper-api"

# LangSmith's OpenTelemetry mode; the content is hidden unless the process runs on a
# developer's machine (see shows_content); a value already set wins
LANGCHAIN_TRACING = {
    "LANGSMITH_TRACING": "true",
    "LANGSMITH_OTEL_ENABLED": "true",
    "LANGSMITH_OTEL_ONLY": "true",
}


def shows_content(env: MutableMapping[str, str]) -> bool:
    """Whether spans may carry the chat: only on a developer's machine, never on a
    deployed host (Vercel sets VERCEL and VERCEL_ENV on every deployment)."""
    return "VERCEL" not in env and env.get("VERCEL_ENV", "local") == "local"


# the catalog ids and the shopper's country a card request carries stay out of spans
_PRODUCTS_PATH = "/v1/products"
_PRODUCTS_HIDDEN = frozenset({"ids", "country"})


def request_attributes(
    request: HTTPConnection, attributes: dict[str, Any]
) -> dict[str, Any]:
    """The span arguments, without the ids and country of GET /v1/products."""
    if request.scope.get("path") != _PRODUCTS_PATH:
        return attributes
    values = attributes.get("values") or {}
    errors = attributes.get("errors") or []
    return {
        **attributes,
        "values": {k: v for k, v in values.items() if k not in _PRODUCTS_HIDDEN},
        # a validation error echoes the value it refused
        "errors": [
            {k: v for k, v in e.items() if k != "input"} if isinstance(e, dict) else e
            for e in errors
        ],
    }


def instrument(
    app: FastAPI,
    settings: Settings,
    environ: MutableMapping[str, str] | None = None,
) -> None:
    env = os.environ if environ is None else environ
    for name, value in LANGCHAIN_TRACING.items():
        env.setdefault(name, value)
    hidden = "false" if shows_content(env) else "true"
    env.setdefault("LANGSMITH_HIDE_INPUTS", hidden)
    env.setdefault("LANGSMITH_HIDE_OUTPUTS", hidden)
    token = settings.logfire_token
    logfire.configure(
        token=token.get_secret_value() if token is not None else None,
        service_name=SERVICE,
        environment=env.get("VERCEL_ENV", "local"),
        send_to_logfire="if-token-present",
        console=False,
    )
    logfire.instrument_fastapi(
        app, excluded_urls="/healthz", request_attributes_mapper=request_attributes
    )
