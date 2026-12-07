"""CoreEmbedder: lazy single load, unit-norm tuples, empty rejection of bad bytes. Stub models only."""

import asyncio
import math
import threading
import time
from io import BytesIO

import numpy as np
import pytest
from coolhunter_api.infrastructure.embedders import CoreEmbedder
from coolhunter_api.platform.errors import ThumbnailRejected
from PIL import Image


def png(color="red") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


class StubCore:
    name = "stub"

    def __init__(self):
        self.calls = []

    def embed(self, images):
        self.calls.append((threading.current_thread(), len(images)))
        out = np.array([[3.0, 4.0]] * len(images), dtype=np.float32)
        return out / np.linalg.norm(out, axis=1, keepdims=True)


def test_embed_returns_unit_norm_tuples():
    core = StubCore()
    embedder = CoreEmbedder("stub", "rev1", lambda: core)
    assert (embedder.name, embedder.revision) == ("stub", "rev1")
    vectors = asyncio.run(embedder.embed([png(), png("blue")]))
    assert len(vectors) == 2
    for vector in vectors:
        assert isinstance(vector, tuple)
        assert all(type(x) is float for x in vector)
        assert math.isclose(sum(x * x for x in vector), 1.0, rel_tol=1e-6)
    assert core.calls[0][0] is not threading.main_thread()


def test_loads_once_under_concurrency():
    loads = []

    def loader():
        loads.append(1)
        time.sleep(0.05)
        return StubCore()

    embedder = CoreEmbedder("stub", "rev1", loader)

    async def go():
        return await asyncio.gather(*(embedder.embed([png()]) for _ in range(5)))

    asyncio.run(go())
    assert len(loads) == 1


def test_not_loaded_until_first_call():
    loads = []
    CoreEmbedder("stub", "rev1", lambda: loads.append(1) or StubCore())
    assert loads == []


def test_bad_image_bytes_rejected():
    embedder = CoreEmbedder("stub", "rev1", StubCore)
    with pytest.raises(ThumbnailRejected) as raised:
        asyncio.run(embedder.embed([png(), b"not an image"]))
    assert str(raised.value) == ""
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


def test_concurrent_embeds_never_overlap_inside_the_model():
    class Probe(StubCore):
        def __init__(self):
            super().__init__()
            self.active = 0
            self.max_active = 0
            self._guard = threading.Lock()

        def embed(self, images):
            with self._guard:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            time.sleep(0.05)
            with self._guard:
                self.active -= 1
            return super().embed(images)

    core = Probe()
    embedder = CoreEmbedder("stub", "rev1", lambda: core)

    async def run():
        await asyncio.gather(*(embedder.embed([png()]) for _ in range(4)))

    asyncio.run(run())
    assert len(core.calls) == 4
    assert core.max_active == 1
