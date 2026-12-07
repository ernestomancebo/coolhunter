"""The private Vercel Blob store, through the `vercel-blob` SDK.

Credentials: a read-write token when one is set, else the Vercel OIDC token (read
again for every operation, as it rotates per request) paired with the store id.
Every operation runs in its own SDK session, so each one gets the credentials of
the moment and a client with our timeout.

Failures leave as UpstreamError with a fixed message: the SDK's own messages and
the transport's can carry delivery URLs (store id, pathname), so they are never
passed on, and the cause is not chained.

Layout (see the D1 plan): `selfies/{owner}/{name}` for uploads the colour study takes
once, and `conversations/{user_key}/{conversation_id}/...` for a Conversation's files.
"""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
from vercel import blob
from vercel.api import session

from coolhunter_api.infrastructure.vercel_oidc import (
    OIDC_TOKEN_ENV,
    TokenSource,
    clean_token,
    oidc_token_source,
)
from coolhunter_api.platform.errors import AppError, UpstreamError
from coolhunter_api.platform.settings import Settings

# the Blob API's limit for one delete request
DELETE_BATCH = 1000
TIMEOUT_SECONDS = 20.0
_RW_PREFIX = "vercel_blob_rw_"

ClientFactory = Callable[[], httpx.AsyncClient]


class BlobNotConfigured(RuntimeError):
    """Neither a read-write token nor a store id (for OIDC) is configured."""

    def __init__(self, reason: str = "") -> None:
        super().__init__(
            reason
            or "Vercel Blob needs COOLHUNTER_BLOB_STORE_ID (with a Vercel OIDC token "
            f"from the request or {OIDC_TOKEN_ENV}) or COOLHUNTER_BLOB_READ_WRITE_TOKEN."
        )


def _store_of(read_write_token: str) -> str:
    """The store id a read-write token embeds: vercel_blob_rw_<store>_<secret>."""
    store, _, secret = read_write_token.removeprefix(_RW_PREFIX).partition("_")
    if not read_write_token.startswith(_RW_PREFIX) or not store or not secret:
        raise BlobNotConfigured(
            "The Blob read-write token is not in the expected form."
        )
    return store


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(TIMEOUT_SECONDS), follow_redirects=False
    )


class BlobConnection:
    """Opens SDK sessions on the store with the credentials of the moment."""

    def __init__(
        self,
        *,
        store_id: str | None = None,
        read_write_token: str | None = None,
        token_source: TokenSource | None = None,
        environ: Mapping[str, str] | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._read_write_token = clean_token(read_write_token)
        self._store_id = clean_token(store_id)
        if self._read_write_token is not None:
            self._store_id = _store_of(self._read_write_token)
        elif self._store_id is None:
            raise BlobNotConfigured()
        self._token_source = token_source or oidc_token_source(environ)
        self._client_factory = client_factory or _default_client

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> BlobConnection:
        token = settings.blob_read_write_token
        return cls(
            store_id=settings.blob_store_id,
            read_write_token=token.get_secret_value() if token else None,
            **kwargs,
        )

    def _credentials(self) -> blob.BlobCredentials:
        assert self._store_id is not None
        if self._read_write_token is not None:
            return blob.BlobCredentials(
                token=self._read_write_token, store_id=self._store_id
            )
        token = clean_token(self._token_source())
        if token is None:
            raise blob.BlobCredentialsError("no Vercel OIDC token")
        return blob.BlobCredentials(
            token=token, store_id=self._store_id, kind=blob.CredentialKind.OIDC
        )

    @asynccontextmanager
    async def session(self, doing: str) -> AsyncIterator[None]:
        """A session for one operation; its failures become UpstreamError."""
        options = blob.BlobServiceOptions(credentials_factory=self._credentials)
        try:
            async with session(
                service_options=[options], httpx_client_factory=self._client_factory
            ):
                yield
        except AppError:
            raise
        except (blob.BlobError, httpx.HTTPError) as error:
            raise UpstreamError(
                f"Blob store failed to {doing} ({type(error).__name__})"
            ) from None

    async def list_blobs(self, prefix: str) -> AsyncIterator[blob.ListBlob]:
        """Every blob under prefix, across pages. Call inside a session."""
        async for item in blob.query_blobs(prefix=prefix, page_size=DELETE_BATCH):
            yield item

    async def delete(self, pathnames: Sequence[str]) -> None:
        """Delete in batches; deleting a missing blob is fine. Call inside a session."""
        for start in range(0, len(pathnames), DELETE_BATCH):
            await blob.delete_blob(list(pathnames[start : start + DELETE_BATCH]))


def _segment(value: str, what: str) -> str:
    if not value or "/" in value or value in (".", ".."):
        raise ValueError(f"{what} must be one path segment")
    return value


def conversation_prefix(user_key: str, conversation_id: str | None = None) -> str:
    """conversations/{user_key}/ or conversations/{user_key}/{conversation_id}/."""
    prefix = f"conversations/{_segment(user_key, 'user_key')}/"
    if conversation_id is None:
        return prefix
    return f"{prefix}{_segment(conversation_id, 'conversation_id')}/"


class BlobConversationBlobs:
    """Deletes a Conversation's files (Boxed photos, crops), or all of a user's."""

    def __init__(self, connection: BlobConnection) -> None:
        self._blob = connection

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        await self._delete_under(conversation_prefix(user_key, conversation_id))

    async def delete_user(self, user_key: str) -> None:
        await self._delete_under(conversation_prefix(user_key))

    async def _delete_under(self, prefix: str) -> None:
        async with self._blob.session("delete conversation files"):
            # listed in full first, so deleting never shifts a page still to come
            names = [item.pathname async for item in self._blob.list_blobs(prefix)]
            await self._blob.delete(names)
