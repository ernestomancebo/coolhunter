"""Chat models on Vercel AI Gateway, through its OpenAI-compatible endpoint.

Every request asks for zero data retention (`providerOptions.gateway.zeroDataRetention`
in the body), so the Gateway routes only to providers with a ZDR agreement and
refuses otherwise. The Gateway takes a Bearer credential: an AI Gateway API key,
or else the deployment's Vercel OIDC token. The OIDC token rotates, so it is read
again on every call and a new client is built when it changes.

Nothing here logs; a prompt may carry profile data.
"""

from collections.abc import Mapping
from typing import Any

import httpx
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from coolhunter_api.infrastructure.turn_cost import GatewayCostCallback
from coolhunter_api.infrastructure.vercel_oidc import (
    OIDC_TOKEN_ENV,
    TokenSource,
    clean_token,
    oidc_token_source,
)
from coolhunter_api.platform.settings import Settings

__all__ = [
    "MAX_TOKENS",
    "OIDC_TOKEN_ENV",
    "ZERO_DATA_RETENTION",
    "GatewayChats",
    "GatewayCredential",
    "GatewayNotConfigured",
    "TokenSource",
]

# a short reply or a structured reading never needs more
MAX_TOKENS = 600
ZERO_DATA_RETENTION: Mapping[str, Any] = {
    "providerOptions": {"gateway": {"zeroDataRetention": True}}
}


class GatewayNotConfigured(RuntimeError):
    """Neither an AI Gateway API key nor a Vercel OIDC token is available."""

    def __init__(self) -> None:
        super().__init__(
            "AI Gateway needs a credential: set AI_GATEWAY_API_KEY "
            f"(or COOLHUNTER_AI_GATEWAY_API_KEY), or run on Vercel with {OIDC_TOKEN_ENV}."
        )


class GatewayCredential:
    """The Bearer credential for the Gateway, read again on every call.

    The API key wins when set. Otherwise `token_source` gives the OIDC token (by
    default the current request's token, else the VERCEL_OIDC_TOKEN variable of
    `environ`). With the default source and no token at build time, building fails
    at once. Calling it raises GatewayNotConfigured when there is none.
    """

    def __init__(
        self,
        api_key: str | None,
        token_source: TokenSource | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._api_key = clean_token(api_key)
        if token_source is None:
            token_source = oidc_token_source(environ)
            if self._api_key is None and clean_token(token_source()) is None:
                raise GatewayNotConfigured()
        self._token_source = token_source

    def __call__(self) -> str:
        credential = self._api_key or clean_token(self._token_source())
        if credential is None:
            raise GatewayNotConfigured()
        return credential


class GatewayChats:
    """Hands out the Gateway chat model, built for the current credential.

    The API key wins when set. Otherwise `token_source` gives the OIDC token on each
    call (by default the current request's token, else the VERCEL_OIDC_TOKEN variable
    of `environ`). With the default source and no token at build time, building fails
    at once.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout: float,
        max_tokens: int = MAX_TOKENS,
        token_source: TokenSource | None = None,
        environ: Mapping[str, str] | None = None,
        http_async_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self._base_url = base_url
        self._timeout = timeout
        self._max_tokens = max_tokens
        self._http = http_async_client
        self._credential = GatewayCredential(api_key, token_source, environ)
        self._built: tuple[str, ChatOpenAI] | None = None

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> GatewayChats:
        key = settings.gateway_api_key
        return cls(
            base_url=str(settings.gateway_base_url),
            model=settings.shopper_model,
            api_key=key.get_secret_value() if key else None,
            timeout=settings.chat_timeout_seconds,
            **kwargs,
        )

    def __call__(self) -> ChatOpenAI:
        credential = self._credential()
        if self._built is None or self._built[0] != credential:
            self._built = (credential, self._build(credential))
        return self._built[1]

    def _build(self, credential: str) -> ChatOpenAI:
        return ChatOpenAI(
            base_url=self._base_url,
            model=self.model,
            api_key=SecretStr(credential),
            timeout=self._timeout,
            max_retries=0,  # llm_guard retries transient errors itself
            temperature=0,
            max_tokens=self._max_tokens,  # type: ignore[call-arg]
            extra_body=dict(ZERO_DATA_RETENTION),
            http_async_client=self._http,
            # each reply's Gateway cost adds to the turn's (turn_cost)
            callbacks=[GatewayCostCallback()],
        )
