"""Photos the chat app uploaded to the private Blob store: read once, then deleted.

The front end uploads to `selfies/{owner}/{name}` (owner = the Clerk user id), so
only that prefix is ever read. The read stops at the upload cap, and the blob is
deleted whatever happens once a read was tried. A photo no Colour study awaits
is deleted unread. A daily sweep deletes any selfie
a failed request left behind, and "forget me" deletes all of an owner's.
"""

from datetime import datetime, timedelta
from typing import Any

from vercel import blob

from coolhunter_api.application.ports import is_selfie_of, selfie_prefix
from coolhunter_api.application.purge import SELFIE_MAX_AGE
from coolhunter_api.infrastructure.blob_store import BlobConnection
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge
from coolhunter_api.platform.settings import Settings

SELFIES = "selfies/"


class BlobSelfieInbox:
    def __init__(self, connection: BlobConnection, *, max_bytes: int) -> None:
        self._blob = connection
        self._max_bytes = max_bytes

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> BlobSelfieInbox:
        return cls(
            BlobConnection.from_settings(settings, **kwargs),
            max_bytes=settings.upload_max_bytes,
        )

    async def take(self, pathname: str, owner: str) -> bytes:
        if not is_selfie_of(pathname, owner):
            raise InvalidPhoto("not this user's selfie")
        async with self._blob.session("hand over the selfie"):
            try:
                return await self._read(pathname)
            finally:
                await self._blob.delete([pathname])

    async def _read(self, pathname: str) -> bytes:
        try:
            async with blob.stream_blob(pathname, access="private") as download:
                size = download.metadata.size
                if size is not None and size > self._max_bytes:
                    raise PhotoTooLarge("the selfie is too large")
                chunks: list[bytes] = []
                total = 0
                async for chunk in download:
                    total += len(chunk)
                    if total > self._max_bytes:
                        raise PhotoTooLarge("the selfie is too large")
                    chunks.append(chunk)
        except blob.BlobNotFoundError:
            raise InvalidPhoto("the selfie is gone") from None
        if total == 0:
            raise InvalidPhoto("the selfie is empty")
        return b"".join(chunks)

    async def discard(self, pathname: str, owner: str) -> None:
        if not is_selfie_of(pathname, owner):
            return
        async with self._blob.session("discard the photo"):
            await self._blob.delete([pathname])

    async def delete_all(self, owner: str) -> None:
        if not owner or "/" in owner or owner in (".", ".."):
            raise ValueError("owner must be one path segment")
        async with self._blob.session("delete the selfies"):
            # listed in full first, so deleting never shifts a page still to come
            names = [
                item.pathname
                async for item in self._blob.list_blobs(selfie_prefix(owner))
            ]
            await self._blob.delete(names)

    async def sweep(self, now: datetime, max_age: timedelta = SELFIE_MAX_AGE) -> int:
        """Delete the selfies uploaded more than max_age before now; return how many."""
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        cutoff = now - max_age
        async with self._blob.session("sweep selfies"):
            stale = [
                item.pathname
                async for item in self._blob.list_blobs(SELFIES)
                if item.uploaded_at < cutoff
            ]
            await self._blob.delete(stale)
        return len(stale)
