"""The closet's pictures in the private Blob store.

`closet-uploads/{user_key}/{garment_id}` holds the photo the browser uploaded
with a link the web app signed; `closet/{user_key}/{garment_id}` holds the
cutout, which only the API writes. Every path is built here from a user_key and
a garment id, so one person's operations never reach another's files.
"""

from datetime import datetime
from typing import Any

from vercel import blob

from coolhunter_api.application.ports import (
    CLOSET_UPLOADS,
    cutout_folder,
    cutout_path,
    parse_upload_path,
    upload_folder,
    upload_path,
)
from coolhunter_api.infrastructure.blob_store import BlobConnection
from coolhunter_api.platform.errors import PhotoMissing, PhotoTooLarge
from coolhunter_api.platform.settings import Settings


class BlobClosetFiles:
    def __init__(self, connection: BlobConnection, *, max_bytes: int) -> None:
        self._blob = connection
        self._max_bytes = max_bytes

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> BlobClosetFiles:
        return cls(
            BlobConnection.from_settings(settings, **kwargs),
            max_bytes=settings.upload_max_bytes,
        )

    async def photo(self, user_key: str, garment_id: str) -> bytes:
        return await self._read(upload_path(user_key, garment_id))

    async def cutout(self, user_key: str, garment_id: str) -> bytes:
        return await self._read(cutout_path(user_key, garment_id))

    async def _read(self, pathname: str) -> bytes:
        """The blob's bytes, read no further than the upload cap."""
        async with self._blob.session("read a closet picture"):
            try:
                async with blob.stream_blob(pathname, access="private") as download:
                    size = download.metadata.size
                    if size is not None and size > self._max_bytes:
                        raise PhotoTooLarge("the photo is too large")
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in download:
                        total += len(chunk)
                        if total > self._max_bytes:
                            raise PhotoTooLarge("the photo is too large")
                        chunks.append(chunk)
            except blob.BlobNotFoundError:
                raise PhotoMissing("the photo is gone") from None
        if total == 0:
            raise PhotoMissing("the photo is empty")
        return b"".join(chunks)

    async def save_cutout(self, user_key: str, garment_id: str, picture: bytes) -> str:
        pathname = cutout_path(user_key, garment_id)
        async with self._blob.session("save a cutout"):
            await blob.put_blob(
                pathname,
                picture,
                access="private",
                content_type="image/webp",
                add_random_suffix=False,
                # a reading that runs again replaces what its last try saved
                allow_overwrite=True,
            )
        return pathname

    async def delete_photo(self, user_key: str, garment_id: str) -> None:
        await self._delete(upload_path(user_key, garment_id))

    async def delete_cutout(self, user_key: str, garment_id: str) -> None:
        await self._delete(cutout_path(user_key, garment_id))

    async def delete_cutouts(self, user_key: str) -> None:
        await self._delete_under(cutout_folder(user_key))

    async def delete_all(self, user_key: str) -> None:
        await self._delete_under(upload_folder(user_key), cutout_folder(user_key))

    async def _delete(self, pathname: str) -> None:
        async with self._blob.session("delete a closet picture"):
            await self._blob.delete([pathname])

    async def _delete_under(self, *prefixes: str) -> None:
        async with self._blob.session("delete closet pictures"):
            # listed in full first, so deleting never shifts a page still to come
            names = [
                item.pathname
                for prefix in prefixes
                async for item in self._blob.list_blobs(prefix)
            ]
            await self._blob.delete(names)

    async def uploads_before(self, before: datetime) -> tuple[tuple[str, str], ...]:
        if before.tzinfo is None:
            raise ValueError("before must be timezone-aware")
        async with self._blob.session("list the closet uploads"):
            old = [
                item.pathname
                async for item in self._blob.list_blobs(CLOSET_UPLOADS)
                if item.uploaded_at < before
            ]
        found = []
        for pathname in old:
            user_key = pathname.removeprefix(CLOSET_UPLOADS).partition("/")[0]
            # a path of another shape is none of ours: no link is signed for one
            if garment_id := parse_upload_path(pathname, user_key):
                found.append((user_key, garment_id))
        return tuple(found)
