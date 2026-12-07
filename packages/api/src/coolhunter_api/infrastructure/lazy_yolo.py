"""An ultralytics model that loads its weights on first use, not at construction."""

import threading
from pathlib import Path
from typing import Any


class LazyYolo:
    """Stands in for `ultralytics.YOLO(path)`; attribute access (`predict`, `names`) loads it once."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._model: Any = None
        self._lock = threading.Lock()

    def load(self) -> Any:
        with self._lock:
            if self._model is None:
                from ultralytics import YOLO

                self._model = YOLO(str(self._path))
            return self._model

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):  # never load for private or dunder lookups
            raise AttributeError(name)
        return getattr(self.load(), name)
