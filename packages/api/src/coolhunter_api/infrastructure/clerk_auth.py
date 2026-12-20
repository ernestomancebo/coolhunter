"""Verifies Clerk session tokens against the instance's JWKS.

A token passes only when it is RS256 (the header is checked before any key is
looked up, so `none` and HS256 never reach a key), its signature matches a key of
the JWKS, `iss` is the instance's issuer, `exp`, `iat` and `sub` are present and the
times hold (a few seconds of leeway), and `azp` (the origin the browser session runs
on) is one of the authorised parties. The list is required and never empty: a
verifier without it cannot be built, so no token skips the `azp` check. A party is
an origin, or an origin pattern whose `*` stands for part of one host label
(letters, digits and hyphens, never a dot, slash or colon), for preview deployments
with generated names: `https://coolhunter-*-team.vercel.app`.

The JWKS is fetched with httpx (a bounded timeout, no redirects) and cached; an
unknown `kid` refetches it once, at most once per cooldown, so random kids cannot
make every request a fetch. Rejections are Unauthorized with a fixed message; a
JWKS that cannot be fetched is UpstreamError, not a 401. No token is ever echoed.
"""

import asyncio
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError, PyJWKSetError

from coolhunter_api.platform import first_use
from coolhunter_api.platform.errors import Unauthorized, UpstreamError
from coolhunter_api.platform.settings import Settings

ALGORITHM = "RS256"
LEEWAY_SECONDS = 5
JWKS_TIMEOUT_SECONDS = 5.0
JWKS_LIFESPAN_SECONDS = 300
REFETCH_COOLDOWN_SECONDS = 30
# Clerk session tokens are well under this; anything longer is not one.
MAX_TOKEN_CHARS = 8192
# The subject becomes a Blob path segment (selfies/{sub}/...).
_SUBJECT = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_REJECTED = "invalid session token"


class ClerkNotConfigured(RuntimeError):
    """No Clerk issuer, or no authorised party, is known."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message
            or "Clerk needs COOLHUNTER_CLERK_PUBLISHABLE_KEY (or the injected "
            "NEXT_PUBLIC_..._CLERK_PUBLISHABLE_KEY), or COOLHUNTER_CLERK_ISSUER."
        )


@dataclass(frozen=True, slots=True)
class VerifiedUser:
    sub: str
    session_id: str | None
    authorized_party: str


class _HttpxJWKClient(PyJWKClient):
    """PyJWKClient fetching with an httpx client instead of urllib."""

    def __init__(self, uri: str, *, http: httpx.Client, **kwargs: Any) -> None:
        super().__init__(uri, **kwargs)
        self._http = http

    def fetch_data(self) -> Any:
        try:
            with first_use.timed("clerk jwks"):
                response = self._http.get(
                    self.uri, timeout=self.timeout, follow_redirects=False
                )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError, ValueError:
            raise PyJWKClientConnectionError("the JWKS could not be fetched") from None
        data = self._as_jwk_set_payload(data)
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(data)
        self._last_successful_fetch = time.monotonic()
        return data


def _party_pattern(party: str) -> re.Pattern[str]:
    """The regular expression for an origin pattern; `*` is within one host label."""
    scheme, separator, host = party.partition("://")
    if not separator or "*" in scheme or not host or host.startswith("*"):
        raise ValueError(
            f"an authorized party pattern must be an origin that does not start with *: {party!r}"
        )
    label = "[A-Za-z0-9-]+"
    return re.compile(label.join(re.escape(piece) for piece in party.split("*")))


class ClerkVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        jwks_url: str,
        authorized_parties: Sequence[str],
        leeway_seconds: float = LEEWAY_SECONDS,
        timeout_seconds: float = JWKS_TIMEOUT_SECONDS,
        refetch_cooldown_seconds: float = REFETCH_COOLDOWN_SECONDS,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        parties = [p.strip() for p in authorized_parties if p.strip()]
        if not parties:
            raise ValueError("a Clerk verifier needs at least one authorized party")
        self._parties = frozenset(p for p in parties if "*" not in p)
        self._patterns = tuple(_party_pattern(p) for p in parties if "*" in p)
        self._leeway = leeway_seconds
        self._jwks = _HttpxJWKClient(
            jwks_url,
            http=http_client or httpx.Client(),
            lifespan=JWKS_LIFESPAN_SECONDS,
            timeout=timeout_seconds,
            cooldown_duration=refetch_cooldown_seconds,
        )

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> ClerkVerifier:
        if settings.clerk_issuer is None or settings.clerk_jwks_url is None:
            raise ClerkNotConfigured()
        if not settings.clerk_authorized_parties:
            raise ClerkNotConfigured(
                "Clerk needs COOLHUNTER_CLERK_AUTHORIZED_PARTIES: the web origin(s)."
            )
        return cls(
            issuer=str(settings.clerk_issuer),
            jwks_url=str(settings.clerk_jwks_url),
            authorized_parties=settings.clerk_authorized_parties,
            **kwargs,
        )

    def _is_authorized(self, azp: str) -> bool:
        return azp in self._parties or any(p.fullmatch(azp) for p in self._patterns)

    async def verify(self, token: str) -> VerifiedUser:
        """The token's user. Raises Unauthorized, or UpstreamError (JWKS unreachable)."""
        # a JWKS fetch blocks, so it runs off the event loop
        return await asyncio.to_thread(self.verify_sync, token)

    def verify_sync(self, token: str) -> VerifiedUser:
        if not token or len(token) > MAX_TOKEN_CHARS:
            raise Unauthorized(_REJECTED)
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise Unauthorized(_REJECTED) from None
        kid = header.get("kid")
        if header.get("alg") != ALGORITHM or not isinstance(kid, str) or not kid:
            raise Unauthorized(_REJECTED)
        try:
            key = self._jwks.get_signing_key(kid)
        except PyJWKClientConnectionError, PyJWKSetError:
            raise UpstreamError("Clerk's signing keys could not be fetched") from None
        except PyJWKClientError:
            raise Unauthorized(_REJECTED) from None
        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "iat", "iss", "sub"]},
            )
        except jwt.PyJWTError:
            raise Unauthorized(_REJECTED) from None
        sub, azp, sid = claims.get("sub"), claims.get("azp"), claims.get("sid")
        if not isinstance(sub, str) or not _SUBJECT.match(sub):
            raise Unauthorized(_REJECTED)
        if not isinstance(azp, str) or not self._is_authorized(azp):
            raise Unauthorized(_REJECTED)
        return VerifiedUser(
            sub=sub,
            session_id=sid if isinstance(sid, str) else None,
            authorized_party=azp,
        )
