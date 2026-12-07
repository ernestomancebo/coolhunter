"""The Embedder port over a coolhunter_core embedder, loaded lazily and run off the event loop."""

import asyncio
import threading
from collections.abc import Callable, Sequence
from io import BytesIO

from coolhunter_core.embedders import Embedder as CoreModel
from PIL import Image

from coolhunter_api.application.ports import Vector
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import ThumbnailRejected


def _decode(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(data))
    image.load()
    return image


class CoreEmbedder:
    """Embeds image bytes with a core model that is loaded on first use."""

    def __init__(
        self, name: str, revision: str, loader: Callable[[], CoreModel]
    ) -> None:
        self.name = name
        self.revision = revision
        self._loader = loader
        self._model: CoreModel | None = None
        self._lock = asyncio.Lock()
        # The shared embedding models are not documented as thread-safe: batches take
        # turns. Held inside the worker thread, so waiting never blocks the loop.
        self._embed_lock = threading.Lock()

    async def _ensure_model(self) -> CoreModel:
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._loader)
            return self._model

    async def embed(self, images: Sequence[bytes]) -> tuple[Vector, ...]:
        try:
            decoded = [_decode(data) for data in images]
        except Exception as error:  # noqa: BLE001 - every decode failure is the same empty ThumbnailRejected, never chained
            raise to_upstream(error, ThumbnailRejected) from None
        model = await self._ensure_model()
        array = await asyncio.to_thread(self._embed_locked, model, decoded)
        return tuple(tuple(float(x) for x in row) for row in array)

    def _embed_locked(self, model: CoreModel, images: list[Image.Image]):
        with self._embed_lock:
            return model.embed(images)
