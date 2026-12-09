"""The Vercel OIDC token, for services that authenticate with it (AI Gateway, Blob).

On Vercel the token arrives with each request in the `x-vercel-oidc-token` header and
rotates, so the HTTP app makes it current for the request with `request_oidc_token`.
Outside a request (builds, local runs after `vercel env pull`) it comes from the
VERCEL_OIDC_TOKEN variable. Nothing here logs or echoes a token.
"""

import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

OIDC_TOKEN_ENV = "VERCEL_OIDC_TOKEN"
OIDC_TOKEN_HEADER = "x-vercel-oidc-token"

TokenSource = Callable[[], str | None]

_request_token: ContextVar[str | None] = ContextVar(
    "coolhunter_vercel_oidc_token", default=None
)


def clean_token(value: str | None) -> str | None:
    """The token without surrounding whitespace; blank reads as None."""
    value = (value or "").strip()
    return value or None


def token_from_headers(headers: Mapping[str, str]) -> str | None:
    """The OIDC token a request carries, whatever the header's case."""
    for name, value in headers.items():
        if name.lower() == OIDC_TOKEN_HEADER:
            return clean_token(value)
    return None


@contextmanager
def request_oidc_token(token: str | None) -> Iterator[None]:
    """Make a request's token current for the block (and the tasks it starts)."""
    reset = _request_token.set(clean_token(token))
    try:
        yield
    finally:
        _request_token.reset(reset)


def oidc_token_source(environ: Mapping[str, str] | None = None) -> TokenSource:
    """The current request's token, else VERCEL_OIDC_TOKEN, read again on each call."""
    env = os.environ if environ is None else environ

    def source() -> str | None:
        return _request_token.get() or clean_token(env.get(OIDC_TOKEN_ENV))

    return source
