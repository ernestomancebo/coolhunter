"""The Keiki client: guarded attachment download and the turn reply calls.

Every URL is checked against the allow-listed HTTPS hosts before a request is made, and
redirects are never followed. Failures raise a `KeikiError` with a fixed message: never
a URL, a token or a body.
"""

import asyncio
from collections.abc import Sequence

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

_ATTEMPTS = 3
_TIMEOUT_SECONDS = 30.0


class KeikiError(Exception):
    """A Keiki call failed; the message is fixed and carries nothing from the request."""

    def __init__(self) -> None:
        super().__init__("Keiki request failed")


class _Retryable(Exception):
    """A 5xx response worth another attempt; carries nothing."""


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class KeikiClient:
    def __init__(self, client: httpx.AsyncClient, hosts: Sequence[str]) -> None:
        self._client = client
        self._hosts = frozenset(host.lower() for host in hosts)

    def check_url(self, url: str) -> bool:
        try:
            parts = httpx.URL(url)
        except httpx.InvalidURL:
            return False
        return (
            parts.scheme.lower() == "https"
            and not parts.userinfo
            and parts.port in (None, 443)
            and parts.host.lower() in self._hosts
        )

    async def download(self, url: str, max_bytes: int) -> bytes:
        if not self.check_url(url):
            raise KeikiError from None
        try:
            async with self._client.stream(
                "GET",
                url,
                headers={"Accept-Encoding": "identity"},
                timeout=_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as response:
                encoding = response.headers.get("content-encoding", "identity")
                if response.status_code != 200 or encoding.strip().lower() not in (
                    "",
                    "identity",
                ):
                    raise KeikiError
                return await self._read(response, max_bytes)
        except KeikiError:
            raise KeikiError from None
        except Exception:  # noqa: BLE001 - never chain a transport error that holds the URL
            raise KeikiError from None

    async def _read(self, response: httpx.Response, max_bytes: int) -> bytes:
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > max_bytes:
            raise KeikiError
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > max_bytes:
                raise KeikiError
        return bytes(body)

    async def send_message(
        self, turn_url: str, token: str, text: str, key: str
    ) -> None:
        await self._post(
            turn_url, "messages", token, {"text": text, "idempotencyKey": key}
        )

    async def complete(
        self, turn_url: str, token: str, status: str, error: str | None = None
    ) -> None:
        payload: dict[str, str] = {"status": status}
        if error is not None:
            payload["error"] = error
        await self._post(turn_url, "complete", token, payload)

    async def _post(
        self, turn_url: str, leaf: str, token: str, payload: dict[str, str]
    ) -> None:
        if not self.check_url(turn_url):
            raise KeikiError from None
        url = f"{turn_url.rstrip('/')}/{leaf}"
        retrying = AsyncRetrying(
            retry=retry_if_exception_type(
                (httpx.ConnectError, httpx.TimeoutException, _Retryable)
            ),
            stop=stop_after_attempt(_ATTEMPTS),
            wait=wait_exponential_jitter(multiplier=0.5, max=4),
            sleep=lambda seconds: _pause(seconds),
            reraise=True,
        )
        try:
            await retrying(self._post_once, url, token, payload)
        except Exception:  # noqa: BLE001 - one fixed error, never chained
            raise KeikiError from None

    async def _post_once(self, url: str, token: str, payload: dict[str, str]) -> None:
        response = await self._client.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=_TIMEOUT_SECONDS,
            follow_redirects=False,
        )
        if response.status_code >= 500:
            raise _Retryable
        if not 200 <= response.status_code < 300:
            raise KeikiError
