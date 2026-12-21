"""The shopper's profile, colour study and hunts on a LangGraph `BaseStore`.

The model-led shopper keeps what lasts beyond a conversation here, as JSON under
a namespace tuple and a key. Every namespace ends with the user_key (the HMAC of
the Clerk user id, never the raw id), so `AgentMemory.forget` finds a person's
records by suffix:

    ("profile", user_key)  key "profile"   the whole Profile
    ("study", user_key)    key "study"     the Colour study in progress
    ("hunts", user_key)    key "<id>"      one hunt each

The routed shopper keeps using the SQL stores; the container picks one set by
`agent_enabled`. These adapters begin empty, so nothing of today's profiles moves.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

import structlog
from langgraph.store.base import BaseStore
from sqlalchemy.ext.asyncio import AsyncEngine

from coolhunter_api.application.ports import ColourStudy, HuntNotFound
from coolhunter_api.domain.hunt import Hunt, opened
from coolhunter_api.domain.profile import Profile
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.infrastructure.pg_stores import profile_lock
from coolhunter_api.platform.errors import UpstreamError

_log = structlog.get_logger(__name__)
_PAGE = 1000


@asynccontextmanager
async def _guard(what: str) -> AsyncIterator[None]:
    """A store failure raises UpstreamError with no detail; the log keeps its kind."""
    try:
        yield
    except (OSError, RuntimeError, ValueError) as error:
        _log.warning(
            "agent_store_failed", store_call=what, error_type=type(error).__name__
        )
        raise to_upstream(error, UpstreamError) from None


class StoreProfileStore:
    """The profile on a LangGraph store.

    `engine` is the shared SQL engine: with it, `mutate` and `forget` hold a
    PostgreSQL advisory lock per user, so two containers never interleave. Without
    it (tests on an in-process store) a per-process lock stands in.
    """

    def __init__(self, store: BaseStore, engine: AsyncEngine | None = None) -> None:
        self._store = store
        self._engine = engine
        self._locks: dict[str, asyncio.Lock] = {}

    @asynccontextmanager
    async def _locked(self, user_key: str) -> AsyncIterator[None]:
        if self._engine is not None:
            async with profile_lock(self._engine, user_key):
                yield
        else:
            async with self._locks.setdefault(user_key, asyncio.Lock()):
                yield

    async def mutate(
        self, user_key: str, change: Callable[[Profile], Profile]
    ) -> Profile:
        async with self._locked(user_key):
            current = await self.load(user_key)
            profile = change(current)
            if profile != current:
                await self.save(user_key, profile)
        return profile

    async def load(self, user_key: str) -> Profile:
        async with _guard("profile load"):
            item = await self._store.aget(("profile", user_key), "profile")
        return Profile() if item is None else Profile.model_validate(item.value)

    async def save(self, user_key: str, profile: Profile) -> None:
        async with _guard("profile save"):
            await self._store.aput(
                ("profile", user_key), "profile", profile.model_dump(mode="json")
            )

    async def forget(self, user_key: str) -> None:
        async with self._locked(user_key), _guard("profile forget"):
            await self._store.adelete(("profile", user_key), "profile")


class StoreColourStudyStore:
    def __init__(self, store: BaseStore) -> None:
        self._store = store

    async def load(self, user_key: str) -> ColourStudy | None:
        async with _guard("study load"):
            item = await self._store.aget(("study", user_key), "study")
        return None if item is None else ColourStudy.model_validate(item.value)

    async def save(self, user_key: str, study: ColourStudy) -> None:
        async with _guard("study save"):
            await self._store.aput(
                ("study", user_key), "study", study.model_dump(mode="json")
            )

    async def clear(self, user_key: str) -> None:
        async with _guard("study clear"):
            await self._store.adelete(("study", user_key), "study")

    async def purge(self, older_than: datetime) -> int:
        """Drop studies idle since before `older_than`."""
        dropped = 0
        async with _guard("study purge"):
            for namespace in await self._store.alist_namespaces(
                prefix=("study",), limit=_PAGE
            ):
                item = await self._store.aget(namespace, "study")
                if item is None:
                    continue
                if ColourStudy.model_validate(item.value).updated_at < older_than:
                    await self._store.adelete(namespace, "study")
                    dropped += 1
        return dropped


class StoreHuntStore:
    """Ids count up from 1 for each user. Two turns of one person at once could
    pick the same id; the second write wins. A person has one open chat."""

    def __init__(self, store: BaseStore) -> None:
        self._store = store

    async def _all(self, user_key: str) -> list[Hunt]:
        async with _guard("hunts list"):
            items = await self._store.asearch(("hunts", user_key), limit=_PAGE)
        return sorted((Hunt.model_validate(i.value) for i in items), key=lambda h: h.id)

    async def _put(self, user_key: str, hunt: Hunt) -> None:
        async with _guard("hunt save"):
            await self._store.aput(
                ("hunts", user_key), str(hunt.id), hunt.model_dump(mode="json")
            )

    async def open_hunts(self, user_key: str) -> list[Hunt]:
        return [h for h in await self._all(user_key) if h.status == "open"]

    async def add(self, user_key: str, text: str, now: datetime) -> Hunt:
        existing = await self._all(user_key)
        hunt = opened(max((h.id for h in existing), default=0) + 1, text, now)
        await self._put(user_key, hunt)
        return hunt

    async def _open(self, user_key: str, hunt_id: int) -> Hunt:
        hunt = next(
            (h for h in await self.open_hunts(user_key) if h.id == hunt_id), None
        )
        if hunt is None:
            raise HuntNotFound(str(hunt_id))
        return hunt

    async def close(self, user_key: str, hunt_id: int) -> Hunt:
        hunt = (await self._open(user_key, hunt_id)).close()
        await self._put(user_key, hunt)
        return hunt

    async def acknowledge(
        self,
        user_key: str,
        hunt_id: int,
        piece: str,
        what: Literal["colour", "budget"],
    ) -> Hunt:
        hunt = (await self._open(user_key, hunt_id)).acknowledge(piece, what)
        await self._put(user_key, hunt)
        return hunt

    async def forget(self, user_key: str) -> None:
        for hunt in await self._all(user_key):
            async with _guard("hunt forget"):
                await self._store.adelete(("hunts", user_key), str(hunt.id))
