"""The ThumbnailFetcher port: a guarded HTTPS download of listing thumbnails."""

import asyncio
from collections.abc import Sequence
from io import BytesIO
from urllib.parse import urljoin

import httpx
from PIL import Image
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import ThumbnailRejected

_ATTEMPTS = 3
_MAX_REDIRECTS = 2
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


class _Retryable(Exception):
    """A response worth another attempt (429 or 5xx); carries nothing."""


class _Refused(Exception):
    """A guard failure; never retried."""


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class HttpThumbnailFetcher:
    """Downloads thumbnails only from allow-listed HTTPS hosts, within a size cap, and only images."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        hosts: Sequence[str],
        max_bytes: int,
        timeout: float,
    ) -> None:
        self._client = client
        self._hosts = frozenset(host.lower() for host in hosts)
        self._max_bytes = max_bytes
        self._timeout = timeout

    async def fetch(self, url: str) -> bytes:
        retrying = AsyncRetrying(
            retry=retry_if_exception_type((httpx.TransportError, _Retryable)),
            stop=stop_after_attempt(_ATTEMPTS),
            wait=wait_exponential_jitter(multiplier=0.5, max=4),
            sleep=lambda seconds: _pause(seconds),
            reraise=True,
        )
        try:
            data = await retrying(self._download, url)
            _check_image(data)
        except Exception as error:  # noqa: BLE001 - every failure is the same empty ThumbnailRejected, never chained
            raise to_upstream(error, ThumbnailRejected) from None
        return data

    def _check_url(self, url: str) -> None:
        parts = httpx.URL(url)
        if parts.scheme.lower() != "https":
            raise _Refused
        if parts.userinfo or parts.port not in (None, 443):
            raise _Refused
        if parts.host.lower() not in self._hosts:
            raise _Refused

    async def _download(self, url: str) -> bytes:
        current = url
        for hop in range(_MAX_REDIRECTS + 1):
            self._check_url(current)
            async with self._client.stream(
                "GET", current, timeout=self._timeout, follow_redirects=False
            ) as response:
                status = response.status_code
                if status in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location or hop == _MAX_REDIRECTS:
                        raise _Refused
                    current = urljoin(current, location)
                    continue
                if status == 429 or status >= 500:
                    raise _Retryable
                if not 200 <= status < 300:
                    raise _Refused
                return await self._read(response)
        raise _Refused

    async def _read(self, response: httpx.Response) -> bytes:
        declared = response.headers.get("content-length")
        if (
            declared is not None
            and declared.isdigit()
            and int(declared) > self._max_bytes
        ):
            raise _Refused
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > self._max_bytes:
                raise _Refused
        return bytes(body)


def _check_image(data: bytes) -> None:
    with Image.open(BytesIO(data)) as image:
        image.verify()
