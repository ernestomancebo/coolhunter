"""The shopper's stores on Postgres (Neon): profiles, conversations and colour studies.

Every row is keyed by the user's anonymised key (an HMAC hex string), never the
Clerk id. Profiles, studies and message parts are JSONB written from the pydantic
models and validated back on load. The tables come from the Alembic migrations
(packages/api/migrations), never from create_all.
"""

import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import psycopg
import structlog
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
    event,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from coolhunter_api.application.ports import (
    ColourStudy,
    Conversation,
    ConversationMessage,
    ConversationRef,
    ConversationTitle,
)
from coolhunter_api.domain.profile import Profile
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform import first_use
from coolhunter_api.platform.errors import ConversationNotFound, UpstreamError

_log = structlog.get_logger()

_DRIVER = "postgresql+psycopg"
_SCHEMES = {"postgres", "postgresql", _DRIVER}
# Neon's pooled endpoint is PgBouncer in transaction mode: no prepared statements.
_CONNECT_ARGS = {"prepare_threshold": None}
# Connections are kept and reused: opening one is several round trips (TCP, TLS,
# auth), and every database call over the wire costs the region's round trip.
# Neon suspends an idle compute after 5 minutes, which closes its connections, so
# a connection older than that is replaced when it is next taken from the pool.
# A ping on every checkout would be one more round trip per database call.
_POOL_SIZE = 5
_POOL_MAX_OVERFLOW = 5
_POOL_RECYCLE_SECONDS = 240
_POOL_TIMEOUT_SECONDS = 10
_TITLE: TypeAdapter[str] = TypeAdapter(ConversationTitle)

metadata = MetaData()
profiles = Table(
    "profiles",
    metadata,
    Column("user_key", Text, primary_key=True),
    Column("profile", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
conversations = Table(
    "conversations",
    metadata,
    Column("id", Text, primary_key=True),
    Column("user_key", Text, nullable=False),
    # creation order, the tie-break when two conversations saw activity at the same time
    Column("seq", BigInteger, Identity(), nullable=False, unique=True),
    Column("title", Text),
    Column("archived", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
conversation_messages = Table(
    "conversation_messages",
    metadata,
    Column(
        "conversation_id",
        Text,
        ForeignKey("conversations.id", ondelete="CASCADE"),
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
Index(
    "conversations_by_user",
    conversations.c.user_key,
    conversations.c.updated_at.desc(),
    conversations.c.seq,
)
Index("conversations_by_activity", conversations.c.updated_at)
Index(
    "conversation_messages_in_order",
    conversation_messages.c.conversation_id,
    conversation_messages.c.seq,
)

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


def time_first_connect(engine: Engine) -> None:
    """Record how long the pool's first connection takes to open (first_use.py).

    Neon wakes an idle compute on the first connection, so on a cold start it is slow.
    """
    started: list[float] = []

    @event.listens_for(engine, "do_connect")
    def before(*_: Any) -> None:  # returning None leaves the connecting to SQLAlchemy
        started.append(time.perf_counter())

    @event.listens_for(engine, "connect")
    def after(*_: Any) -> None:
        if started:
            first_use.record("database connect", time.perf_counter() - started.pop(0))


def create_engine(url: str) -> AsyncEngine:
    """An async engine for the shopper stores. Connects lazily; dispose() it on shutdown."""
    engine = create_async_engine(
        psycopg_url(url),
        connect_args=dict(_CONNECT_ARGS),
        pool_size=_POOL_SIZE,
        max_overflow=_POOL_MAX_OVERFLOW,
        pool_recycle=_POOL_RECYCLE_SECONDS,
        pool_timeout=_POOL_TIMEOUT_SECONDS,
    )
    time_first_connect(engine.sync_engine)
    return engine


@asynccontextmanager
async def _transaction(
    engine: AsyncEngine, what: str
) -> AsyncIterator[AsyncConnection]:
    """One transaction; a database failure raises UpstreamError with no detail."""
    try:
        async with engine.begin() as connection:
            yield connection
    except (SQLAlchemyError, psycopg.Error, OSError) as error:
        _log.warning(
            "shopper_store_failed", store_call=what, error_type=type(error).__name__
        )
        raise to_upstream(error, UpstreamError) from None


_PROFILE_LOCK_NAMESPACE = "coolhunter.profile:"


async def _lock_profile(connection: AsyncConnection, user_key: str) -> None:
    """Hold a transaction-scoped advisory lock on this user's profile.

    A stable 64-bit hash of a namespaced key; Postgres frees it when the
    transaction ends, whether it commits or fails.
    """
    await connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": _PROFILE_LOCK_NAMESPACE + user_key},
    )


@asynccontextmanager
async def profile_lock(engine: AsyncEngine, user_key: str) -> AsyncIterator[None]:
    """Serialize work on one user's profile across every container sharing the
    database. Nothing awaited inside may call a model or provider."""
    async with _transaction(engine, "profile lock") as connection:
        await _lock_profile(connection, user_key)
        yield


class SqlProfileStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def mutate(
        self, user_key: str, change: Callable[[Profile], Profile]
    ) -> Profile:
        async with _transaction(self._engine, "profile mutate") as connection:
            await _lock_profile(connection, user_key)
            stored = await connection.scalar(
                select(profiles.c.profile).where(profiles.c.user_key == user_key)
            )
            current = Profile() if stored is None else Profile.model_validate(stored)
            profile = change(current)
            if profile != current:
                document = profile.model_dump(mode="json")
                await connection.execute(
                    insert(profiles)
                    .values(user_key=user_key, profile=document, updated_at=func.now())
                    .on_conflict_do_update(
                        index_elements=[profiles.c.user_key],
                        set_={"profile": document, "updated_at": func.now()},
                    )
                )
        return profile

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
            await _lock_profile(connection, user_key)
            await connection.execute(
                delete(profiles).where(profiles.c.user_key == user_key)
            )


def _conversation(row) -> Conversation:
    return Conversation(
        id=row.id,
        title=row.title,
        archived=row.archived,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


_CONVERSATION_COLUMNS = (
    conversations.c.id,
    conversations.c.title,
    conversations.c.archived,
    conversations.c.created_at,
    conversations.c.updated_at,
)


class SqlConversationHistory:
    """Conversation ids are random UUID hex strings unless the caller picks one.

    Another user's conversation reads as unknown.
    """

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @staticmethod
    async def _lock_owned(
        connection: AsyncConnection, user_key: str, conversation_id: str
    ) -> Conversation:
        """The conversation, locked for this transaction.

        Raises ConversationNotFound.
        """
        row = (
            await connection.execute(
                select(*_CONVERSATION_COLUMNS)
                .where(
                    conversations.c.id == conversation_id,
                    conversations.c.user_key == user_key,
                )
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            raise ConversationNotFound("no such conversation")
        return _conversation(row)

    async def list_conversations(self, user_key: str) -> tuple[Conversation, ...]:
        async with _transaction(self._engine, "conversation list") as connection:
            rows = (
                await connection.execute(
                    select(*_CONVERSATION_COLUMNS)
                    .where(conversations.c.user_key == user_key)
                    .order_by(conversations.c.updated_at.desc(), conversations.c.seq)
                )
            ).all()
        return tuple(_conversation(row) for row in rows)

    async def get_conversation(
        self, user_key: str, conversation_id: str
    ) -> Conversation | None:
        async with _transaction(self._engine, "conversation get") as connection:
            row = (
                await connection.execute(
                    select(*_CONVERSATION_COLUMNS).where(
                        conversations.c.id == conversation_id,
                        conversations.c.user_key == user_key,
                    )
                )
            ).one_or_none()
        return None if row is None else _conversation(row)

    async def create_conversation(
        self,
        user_key: str,
        at: datetime,
        title: str | None = None,
        conversation_id: str | None = None,
    ) -> Conversation:
        conversation = Conversation(
            id=conversation_id or uuid.uuid4().hex,
            title=title,
            created_at=at,
            updated_at=at,
        )
        async with _transaction(self._engine, "conversation create") as connection:
            created = await connection.scalar(
                insert(conversations)
                .values(
                    id=conversation.id,
                    user_key=user_key,
                    title=conversation.title,
                    archived=conversation.archived,
                    created_at=conversation.created_at,
                    updated_at=conversation.updated_at,
                )
                .on_conflict_do_nothing(index_elements=[conversations.c.id])
                .returning(conversations.c.id)
            )
            if created is None:
                # the id is taken: the user's own conversation is opened again as it is
                row = (
                    await connection.execute(
                        select(*_CONVERSATION_COLUMNS).where(
                            conversations.c.id == conversation.id,
                            conversations.c.user_key == user_key,
                        )
                    )
                ).one_or_none()
                if row is None:
                    raise ConversationNotFound("no such conversation")
                return _conversation(row)
        return conversation

    async def rename_conversation(
        self, user_key: str, conversation_id: str, title: str
    ) -> None:
        async with _transaction(self._engine, "conversation rename") as connection:
            await self._lock_owned(connection, user_key, conversation_id)
            await connection.execute(
                update(conversations)
                .where(conversations.c.id == conversation_id)
                .values(title=_TITLE.validate_python(title))
            )

    async def set_archived(
        self, user_key: str, conversation_id: str, archived: bool
    ) -> None:
        async with _transaction(self._engine, "conversation archive") as connection:
            await self._lock_owned(connection, user_key, conversation_id)
            await connection.execute(
                update(conversations)
                .where(conversations.c.id == conversation_id)
                .values(archived=archived)
            )

    async def delete_conversation(self, user_key: str, conversation_id: str) -> None:
        async with _transaction(self._engine, "conversation delete") as connection:
            await connection.execute(
                delete(conversations).where(
                    conversations.c.id == conversation_id,
                    conversations.c.user_key == user_key,
                )
            )

    async def load_messages(
        self, user_key: str, conversation_id: str
    ) -> tuple[ConversationMessage, ...]:
        async with _transaction(self._engine, "messages load") as connection:
            owned = await connection.scalar(
                select(conversations.c.id).where(
                    conversations.c.id == conversation_id,
                    conversations.c.user_key == user_key,
                )
            )
            if owned is None:
                raise ConversationNotFound("no such conversation")
            rows = (
                await connection.execute(
                    select(conversation_messages)
                    .where(conversation_messages.c.conversation_id == conversation_id)
                    .order_by(conversation_messages.c.seq)
                )
            ).all()
        return tuple(
            ConversationMessage(
                id=row.id,
                role=row.role,
                text=row.text,
                parts=tuple(row.parts),
                created_at=row.created_at,
            )
            for row in rows
        )

    async def append_message(
        self, user_key: str, conversation_id: str, message: ConversationMessage
    ) -> None:
        fields = {
            "role": message.role,
            "text": message.text,
            "parts": list(message.model_dump(mode="json")["parts"]),
            "created_at": message.created_at,
        }
        async with _transaction(self._engine, "message append") as connection:
            await self._lock_owned(connection, user_key, conversation_id)
            await connection.execute(
                insert(conversation_messages)
                .values(
                    conversation_id=conversation_id,
                    id=message.id,
                    user_key=user_key,
                    **fields,
                )
                .on_conflict_do_update(
                    index_elements=[
                        conversation_messages.c.conversation_id,
                        conversation_messages.c.id,
                    ],
                    set_=fields,  # seq stays: a replaced message keeps its place
                )
            )
            await connection.execute(
                update(conversations)
                .where(conversations.c.id == conversation_id)
                .values(
                    updated_at=func.greatest(
                        conversations.c.updated_at, message.created_at
                    )
                )
            )

    async def expired(self, older_than: datetime) -> tuple[ConversationRef, ...]:
        async with _transaction(self._engine, "expired conversations") as connection:
            rows = (
                await connection.execute(
                    select(conversations.c.user_key, conversations.c.id)
                    .where(conversations.c.updated_at < older_than)
                    .order_by(conversations.c.seq)
                )
            ).all()
        return tuple(
            ConversationRef(user_key=row.user_key, conversation_id=row.id)
            for row in rows
        )

    async def forget(self, user_key: str) -> None:
        async with _transaction(self._engine, "conversation forget") as connection:
            await connection.execute(
                delete(conversations).where(conversations.c.user_key == user_key)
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
