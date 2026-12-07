"""The shopper's stores on Postgres (Neon): profiles, chat threads and colour studies.

Every row is keyed by the user's anonymised key (an HMAC hex string), never the
Clerk id. Profiles, studies and message parts are JSONB written from the pydantic
models and validated back on load. The tables come from the Alembic migrations
(packages/api/migrations), never from create_all.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

import psycopg
from pydantic import TypeAdapter
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Table,
    Text,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from coolhunter_api.application.ports import (
    ColourStudy,
    Thread,
    ThreadMessage,
    ThreadRef,
    ThreadTitle,
)
from coolhunter_api.domain.profile import Profile
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import ThreadNotFound, UpstreamError

logger = logging.getLogger(__name__)

_DRIVER = "postgresql+psycopg"
_SCHEMES = {"postgres", "postgresql", _DRIVER}
# Neon's pooled endpoint is PgBouncer in transaction mode: no prepared statements.
_CONNECT_ARGS = {"prepare_threshold": None}
_TITLE: TypeAdapter[str] = TypeAdapter(ThreadTitle)

metadata = MetaData()
profiles = Table(
    "profiles",
    metadata,
    Column("user_key", Text, primary_key=True),
    Column("profile", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
threads = Table(
    "threads",
    metadata,
    Column("id", Text, primary_key=True),
    Column("user_key", Text, nullable=False),
    # creation order, the tie-break when two threads saw activity at the same time
    Column("seq", BigInteger, Identity(), nullable=False, unique=True),
    Column("title", Text),
    Column("archived", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
thread_messages = Table(
    "thread_messages",
    metadata,
    Column(
        "thread_id",
        Text,
        ForeignKey("threads.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("id", Text, primary_key=True),
    Column("user_key", Text, nullable=False),
    # arrival order; a replaced message keeps its place
    Column("seq", BigInteger, Identity(), nullable=False),
    Column("role", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("parts", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
# the history list, and the purge sweep
Index("threads_by_user", threads.c.user_key, threads.c.updated_at.desc(), threads.c.seq)
Index("threads_by_activity", threads.c.updated_at)
Index("thread_messages_in_order", thread_messages.c.thread_id, thread_messages.c.seq)

colour_studies = Table(
    "colour_studies",
    metadata,
    Column("user_key", Text, primary_key=True),
    Column("study", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


def psycopg_url(url: str) -> URL:
    """Neon's postgres:// or postgresql:// URL on the psycopg (v3) driver.

    The query (sslmode, channel_binding) is kept. The URL is never echoed back.
    """
    try:
        parsed = make_url(url)
    except ArgumentError:
        raise ValueError("not a database URL") from None
    if parsed.drivername not in _SCHEMES:
        raise ValueError("must be a postgres:// or postgresql:// URL")
    return parsed.set(drivername=_DRIVER)


def create_engine(url: str) -> AsyncEngine:
    """An async engine for the shopper stores. Connects lazily; dispose() it on shutdown."""
    return create_async_engine(
        psycopg_url(url),
        connect_args=dict(_CONNECT_ARGS),
        pool_pre_ping=True,  # Neon closes idle connections when it scales to zero
    )


@asynccontextmanager
async def _transaction(
    engine: AsyncEngine, what: str
) -> AsyncIterator[AsyncConnection]:
    """One transaction; a database failure raises UpstreamError with no detail."""
    try:
        async with engine.begin() as connection:
            yield connection
    except (SQLAlchemyError, psycopg.Error, OSError) as error:
        logger.warning("shopper store %s failed: %s", what, type(error).__name__)
        raise to_upstream(error, UpstreamError) from None


class SqlProfileStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def load(self, user_key: str) -> Profile:
        async with _transaction(self._engine, "profile load") as connection:
            stored = await connection.scalar(
                select(profiles.c.profile).where(profiles.c.user_key == user_key)
            )
        return Profile() if stored is None else Profile.model_validate(stored)

    async def save(self, user_key: str, profile: Profile) -> None:
        document = profile.model_dump(mode="json")
        async with _transaction(self._engine, "profile save") as connection:
            await connection.execute(
                insert(profiles)
                .values(user_key=user_key, profile=document, updated_at=func.now())
                .on_conflict_do_update(
                    index_elements=[profiles.c.user_key],
                    set_={"profile": document, "updated_at": func.now()},
                )
            )

    async def forget(self, user_key: str) -> None:
        async with _transaction(self._engine, "profile forget") as connection:
            await connection.execute(
                delete(profiles).where(profiles.c.user_key == user_key)
            )


def _thread(row) -> Thread:
    return Thread(
        id=row.id,
        title=row.title,
        archived=row.archived,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


_THREAD_COLUMNS = (
    threads.c.id,
    threads.c.title,
    threads.c.archived,
    threads.c.created_at,
    threads.c.updated_at,
)


class SqlThreadStore:
    """Thread ids are random UUID hex strings unless the caller picks one.

    Another user's thread reads as unknown.
    """

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @staticmethod
    async def _lock_owned(
        connection: AsyncConnection, user_key: str, thread_id: str
    ) -> Thread:
        """The thread, locked for this transaction. Raises ThreadNotFound."""
        row = (
            await connection.execute(
                select(*_THREAD_COLUMNS)
                .where(threads.c.id == thread_id, threads.c.user_key == user_key)
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            raise ThreadNotFound("no such thread")
        return _thread(row)

    async def list_threads(self, user_key: str) -> tuple[Thread, ...]:
        async with _transaction(self._engine, "thread list") as connection:
            rows = (
                await connection.execute(
                    select(*_THREAD_COLUMNS)
                    .where(threads.c.user_key == user_key)
                    .order_by(threads.c.updated_at.desc(), threads.c.seq)
                )
            ).all()
        return tuple(_thread(row) for row in rows)

    async def get_thread(self, user_key: str, thread_id: str) -> Thread | None:
        async with _transaction(self._engine, "thread get") as connection:
            row = (
                await connection.execute(
                    select(*_THREAD_COLUMNS).where(
                        threads.c.id == thread_id, threads.c.user_key == user_key
                    )
                )
            ).one_or_none()
        return None if row is None else _thread(row)

    async def create_thread(
        self,
        user_key: str,
        at: datetime,
        title: str | None = None,
        thread_id: str | None = None,
    ) -> Thread:
        thread = Thread(
            id=thread_id or uuid.uuid4().hex,
            title=title,
            created_at=at,
            updated_at=at,
        )
        async with _transaction(self._engine, "thread create") as connection:
            created = await connection.scalar(
                insert(threads)
                .values(
                    id=thread.id,
                    user_key=user_key,
                    title=thread.title,
                    archived=thread.archived,
                    created_at=thread.created_at,
                    updated_at=thread.updated_at,
                )
                .on_conflict_do_nothing(index_elements=[threads.c.id])
                .returning(threads.c.id)
            )
            if created is None:
                # the id is taken: the user's own thread is opened again as it is
                row = (
                    await connection.execute(
                        select(*_THREAD_COLUMNS).where(
                            threads.c.id == thread.id, threads.c.user_key == user_key
                        )
                    )
                ).one_or_none()
                if row is None:
                    raise ThreadNotFound("no such thread")
                return _thread(row)
        return thread

    async def rename_thread(self, user_key: str, thread_id: str, title: str) -> None:
        async with _transaction(self._engine, "thread rename") as connection:
            await self._lock_owned(connection, user_key, thread_id)
            await connection.execute(
                update(threads)
                .where(threads.c.id == thread_id)
                .values(title=_TITLE.validate_python(title))
            )

    async def set_archived(self, user_key: str, thread_id: str, archived: bool) -> None:
        async with _transaction(self._engine, "thread archive") as connection:
            await self._lock_owned(connection, user_key, thread_id)
            await connection.execute(
                update(threads)
                .where(threads.c.id == thread_id)
                .values(archived=archived)
            )

    async def delete_thread(self, user_key: str, thread_id: str) -> None:
        async with _transaction(self._engine, "thread delete") as connection:
            await connection.execute(
                delete(threads).where(
                    threads.c.id == thread_id, threads.c.user_key == user_key
                )
            )

    async def load_messages(
        self, user_key: str, thread_id: str
    ) -> tuple[ThreadMessage, ...]:
        async with _transaction(self._engine, "messages load") as connection:
            owned = await connection.scalar(
                select(threads.c.id).where(
                    threads.c.id == thread_id, threads.c.user_key == user_key
                )
            )
            if owned is None:
                raise ThreadNotFound("no such thread")
            rows = (
                await connection.execute(
                    select(thread_messages)
                    .where(thread_messages.c.thread_id == thread_id)
                    .order_by(thread_messages.c.seq)
                )
            ).all()
        return tuple(
            ThreadMessage(
                id=row.id,
                role=row.role,
                text=row.text,
                parts=tuple(row.parts),
                created_at=row.created_at,
            )
            for row in rows
        )

    async def append_message(
        self, user_key: str, thread_id: str, message: ThreadMessage
    ) -> None:
        fields = {
            "role": message.role,
            "text": message.text,
            "parts": list(message.model_dump(mode="json")["parts"]),
            "created_at": message.created_at,
        }
        async with _transaction(self._engine, "message append") as connection:
            await self._lock_owned(connection, user_key, thread_id)
            await connection.execute(
                insert(thread_messages)
                .values(thread_id=thread_id, id=message.id, user_key=user_key, **fields)
                .on_conflict_do_update(
                    index_elements=[thread_messages.c.thread_id, thread_messages.c.id],
                    set_=fields,  # seq stays: a replaced message keeps its place
                )
            )
            await connection.execute(
                update(threads)
                .where(threads.c.id == thread_id)
                .values(
                    updated_at=func.greatest(threads.c.updated_at, message.created_at)
                )
            )

    async def expired(self, older_than: datetime) -> tuple[ThreadRef, ...]:
        async with _transaction(self._engine, "expired threads") as connection:
            rows = (
                await connection.execute(
                    select(threads.c.user_key, threads.c.id)
                    .where(threads.c.updated_at < older_than)
                    .order_by(threads.c.seq)
                )
            ).all()
        return tuple(ThreadRef(user_key=row.user_key, thread_id=row.id) for row in rows)

    async def forget(self, user_key: str) -> None:
        async with _transaction(self._engine, "thread forget") as connection:
            await connection.execute(
                delete(threads).where(threads.c.user_key == user_key)
            )


class SqlColourStudyStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def load(self, user_key: str) -> ColourStudy | None:
        async with _transaction(self._engine, "study load") as connection:
            stored = await connection.scalar(
                select(colour_studies.c.study).where(
                    colour_studies.c.user_key == user_key
                )
            )
        return None if stored is None else ColourStudy.model_validate(stored)

    async def save(self, user_key: str, study: ColourStudy) -> None:
        values = {
            "study": study.model_dump(mode="json"),
            "updated_at": study.updated_at,
        }
        async with _transaction(self._engine, "study save") as connection:
            await connection.execute(
                insert(colour_studies)
                .values(user_key=user_key, **values)
                .on_conflict_do_update(
                    index_elements=[colour_studies.c.user_key], set_=values
                )
            )

    async def clear(self, user_key: str) -> None:
        async with _transaction(self._engine, "study clear") as connection:
            await connection.execute(
                delete(colour_studies).where(colour_studies.c.user_key == user_key)
            )

    async def purge(self, older_than: datetime) -> int:
        async with _transaction(self._engine, "study purge") as connection:
            result = await connection.execute(
                delete(colour_studies).where(colour_studies.c.updated_at < older_than)
            )
        return result.rowcount
