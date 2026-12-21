"""The ConversationStore port on SQLite: chat state as text, numbers and links only."""

import asyncio
import json
from collections.abc import Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import structlog
from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    delete,
    event,
    func,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from coolhunter_api.application.ports import MAX_STORED_MESSAGES, ConversationState
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import UpstreamError

_log = structlog.get_logger()

_metadata = MetaData()
_conversations = Table(
    "conversations",
    _metadata,
    Column("key", String, primary_key=True),
    Column("session", Integer, nullable=False),
    # UTC, fixed-width ISO text, so string order is time order
    Column("updated_at", String, nullable=False),
)
_garments = Table(
    "garments",
    _metadata,
    Column("key", String, primary_key=True),
    Column("id", Integer, primary_key=True),
    Column("person_label", String, nullable=False),
    Column("class_name", String, nullable=False),
    Column("description", Text),
    Column("status", String, nullable=False),
    Column("listing_ids", Text, nullable=False),  # JSON list of ids
)
_listings = Table(
    "listings",
    _metadata,
    Column("key", String, primary_key=True),
    Column("id", String, primary_key=True),
    Column("garment_id", Integer),
    Column("title", Text, nullable=False),
    Column("price", String),  # Decimal as text
    Column("currency", String),
    Column("merchant", String),
    Column("link", Text, nullable=False),
    Column("rank", Integer, nullable=False),
    Column("score", Float),
)
_messages = Table(
    "messages",
    _metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("key", String, nullable=False, index=True),
    Column("session", Integer, nullable=False),
    Column("role", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("at", String, nullable=False),
)
_corrections = Table(
    "corrections",
    _metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("key", String, nullable=False, index=True),
    Column("garment_id", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("at", String, nullable=False),
)
_budgets = Table(
    "budgets",
    _metadata,
    Column("key", String, primary_key=True),
    Column("garment_id", Integer),
    Column("band_index", Integer),
    Column("max_price", String),
)
_KEYED = (_garments, _listings, _messages, _corrections, _budgets)


# Fifty milliseconds apart: about the five seconds busy_timeout waits for.
_WAL_ATTEMPTS = 100
_WAL_RETRY_SECONDS = 0.05


def _pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


async def _use_wal(engine: AsyncEngine) -> None:
    """Switch the file to WAL, which it keeps for every later connection.

    SQLite refuses the switch at once, without waiting out busy_timeout, while
    another connection holds the write lock (as a worker starting on the same
    fresh file does), so the switch is retried here until that lock is let go.
    """
    for attempt in range(_WAL_ATTEMPTS):
        try:
            async with engine.connect() as connection:
                await connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            return
        except OperationalError as error:
            if "locked" not in str(error) or attempt == _WAL_ATTEMPTS - 1:
                raise
            await asyncio.sleep(_WAL_RETRY_SECONDS)


def _stamp(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def _decimal(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _listing_row(
    key: str, garment_id: int | None, listing: StoredListing
) -> dict[str, object]:
    return {
        "key": key,
        "id": listing.id,
        "garment_id": garment_id,
        "title": listing.title,
        "price": _text(listing.price),
        "currency": listing.currency,
        "merchant": listing.merchant,
        "link": listing.link,
        "rank": listing.rank,
        "score": listing.score,
    }


class SqliteConversationStore:
    """Chat memory per hashed Conversation id. Never holds image or crop bytes."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._engine: AsyncEngine | None = None

    async def start(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_async_engine(f"sqlite+aiosqlite:///{self._path}")
        event.listen(engine.sync_engine, "connect", _pragmas)
        try:
            await _use_wal(engine)
            async with engine.connect() as connection:
                # The write lock first, so workers starting on a fresh file take turns.
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
                await connection.run_sync(_metadata.create_all)
                await connection.commit()
        except BaseException:
            await engine.dispose()
            raise
        self._engine = engine

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None

    @asynccontextmanager
    async def _write(self, what: str):
        """One atomic write transaction; failures leave no trace and raise UpstreamError."""
        if self._engine is None:
            raise RuntimeError("SqliteConversationStore.start() has not been called")
        try:
            async with self._engine.connect() as connection:
                # BEGIN IMMEDIATE takes the write lock first, so read-then-write
                # sequences are atomic across tasks and processes.
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
                yield connection
                await connection.commit()
        except (SQLAlchemyError, OSError) as error:
            _log.warning(
                "conversation_write_failed",
                operation=what,
                error_type=type(error).__name__,
            )
            raise to_upstream(error, UpstreamError) from None

    async def _touch(
        self, connection: AsyncConnection, key: str, at: datetime, session: int | None
    ) -> int:
        """Create the conversation if new, bump updated_at (and session); return the session."""
        current = await connection.scalar(
            select(_conversations.c.session).where(_conversations.c.key == key)
        )
        number = current if session is None else session
        if number is None:
            number = 0
        await connection.execute(
            insert(_conversations)
            .values(key=key, session=number, updated_at=_stamp(at))
            .on_conflict_do_update(
                index_elements=[_conversations.c.key],
                # never backwards: a late write must not make a live chat look stale
                set_={
                    "session": number,
                    "updated_at": func.max(_conversations.c.updated_at, _stamp(at)),
                },
            )
        )
        return number

    async def load(
        self, conversation_key: str, message_limit: int = 20
    ) -> ConversationState | None:
        if self._engine is None:
            raise RuntimeError("SqliteConversationStore.start() has not been called")
        key = conversation_key
        try:
            async with self._engine.connect() as connection:
                # One deferred transaction: every read sees the same snapshot.
                await connection.exec_driver_sql("BEGIN")
                head = (
                    await connection.execute(
                        select(_conversations).where(_conversations.c.key == key)
                    )
                ).one_or_none()
                if head is None:
                    return None
                garment_rows = (
                    await connection.execute(
                        select(_garments)
                        .where(_garments.c.key == key)
                        .order_by(_garments.c.id)
                    )
                ).all()
                listing_rows = (
                    await connection.execute(
                        select(_listings).where(_listings.c.key == key)
                    )
                ).all()
                message_rows = (
                    await connection.execute(
                        select(_messages)
                        .where(_messages.c.key == key)
                        .order_by(_messages.c.seq.desc())
                        .limit(max(message_limit, 0))
                    )
                ).all()
                correction_rows = (
                    await connection.execute(
                        select(_corrections)
                        .where(_corrections.c.key == key)
                        .order_by(_corrections.c.seq)
                    )
                ).all()
                budget_row = (
                    await connection.execute(
                        select(_budgets).where(_budgets.c.key == key)
                    )
                ).one_or_none()
        except (SQLAlchemyError, OSError) as error:
            _log.warning("conversation_load_failed", error_type=type(error).__name__)
            raise to_upstream(error, UpstreamError) from None
        return ConversationState(
            session=head.session,
            garments=tuple(
                StoredGarment(
                    id=row.id,
                    person_label=row.person_label,
                    class_name=row.class_name,
                    description=row.description,
                    status=row.status,
                    listing_ids=tuple(json.loads(row.listing_ids)),
                )
                for row in garment_rows
            ),
            listings={
                row.id: StoredListing(
                    id=row.id,
                    title=row.title,
                    price=_decimal(row.price),
                    currency=row.currency,
                    merchant=row.merchant,
                    link=row.link,
                    rank=row.rank,
                    score=row.score,
                )
                for row in listing_rows
            },
            messages=tuple(
                ChatMessage(role=row.role, text=row.text, at=_parse(row.at))
                for row in reversed(message_rows)
            ),
            corrections=tuple(
                Correction(garment_id=row.garment_id, text=row.text, at=_parse(row.at))
                for row in correction_rows
            ),
            budget=None
            if budget_row is None
            else Budget(
                garment_id=budget_row.garment_id,
                band_index=budget_row.band_index,
                max_price=_decimal(budget_row.max_price),
            ),
            updated_at=_parse(head.updated_at),
        )

    async def start_session(
        self,
        conversation_key: str,
        garments: Sequence[StoredGarment],
        listings: Sequence[StoredListing],
        at: datetime,
    ) -> None:
        key = conversation_key
        owner = {
            listing_id: garment.id
            for garment in garments
            for listing_id in garment.listing_ids
        }
        async with self._write("start_session") as connection:
            previous = await connection.scalar(
                select(_conversations.c.session).where(_conversations.c.key == key)
            )
            await self._touch(connection, key, at, (previous or 0) + 1)
            for table in (_garments, _listings, _corrections, _budgets):
                await connection.execute(delete(table).where(table.c.key == key))
            if garments:
                await connection.execute(
                    insert(_garments),
                    [
                        {
                            "key": key,
                            "id": g.id,
                            "person_label": g.person_label,
                            "class_name": g.class_name,
                            "description": g.description,
                            "status": g.status,
                            "listing_ids": json.dumps(list(g.listing_ids)),
                        }
                        for g in garments
                    ],
                )
            if listings:
                await connection.execute(
                    insert(_listings),
                    [_listing_row(key, owner.get(x.id), x) for x in listings],
                )

    async def append_message(self, conversation_key: str, message: ChatMessage) -> None:
        key = conversation_key
        async with self._write("append_message") as connection:
            session = await self._touch(connection, key, message.at, None)
            await connection.execute(
                insert(_messages).values(
                    key=key,
                    session=session,
                    role=message.role,
                    text=message.text,
                    at=_stamp(message.at),
                )
            )
            newest = (
                select(_messages.c.seq)
                .where(_messages.c.key == key)
                .order_by(_messages.c.seq.desc())
                .limit(MAX_STORED_MESSAGES)
            )
            await connection.execute(
                delete(_messages).where(
                    _messages.c.key == key, _messages.c.seq.not_in(newest)
                )
            )

    async def save_listings(
        self,
        conversation_key: str,
        garment_id: int,
        listings: Sequence[StoredListing],
        status: Literal["found", "not_found", "refused"],
        at: datetime,
    ) -> None:
        key = conversation_key
        async with self._write("save_listings") as connection:
            await self._touch(connection, key, at, None)
            await connection.execute(
                delete(_listings).where(
                    _listings.c.key == key, _listings.c.garment_id == garment_id
                )
            )
            if listings:
                await connection.execute(
                    insert(_listings),
                    [_listing_row(key, garment_id, x) for x in listings],
                )
            await connection.execute(
                update(_garments)
                .where(_garments.c.key == key, _garments.c.id == garment_id)
                .values(
                    status=status,
                    listing_ids=json.dumps([x.id for x in listings]),
                )
            )

    async def set_budget(
        self, conversation_key: str, budget: Budget, at: datetime
    ) -> None:
        key = conversation_key
        async with self._write("set_budget") as connection:
            await self._touch(connection, key, at, None)
            values = {
                "garment_id": budget.garment_id,
                "band_index": budget.band_index,
                "max_price": _text(budget.max_price),
            }
            await connection.execute(
                insert(_budgets)
                .values(key=key, **values)
                .on_conflict_do_update(index_elements=[_budgets.c.key], set_=values)
            )

    async def add_correction(
        self, conversation_key: str, correction: Correction
    ) -> None:
        key = conversation_key
        async with self._write("add_correction") as connection:
            await self._touch(connection, key, correction.at, None)
            await connection.execute(
                insert(_corrections).values(
                    key=key,
                    garment_id=correction.garment_id,
                    text=correction.text,
                    at=_stamp(correction.at),
                )
            )

    async def forget(self, conversation_key: str) -> None:
        async with self._write("forget") as connection:
            await self._delete_keys(connection, [conversation_key])

    async def purge(self, older_than: datetime) -> int:
        async with self._write("purge") as connection:
            stale = (
                await connection.scalars(
                    select(_conversations.c.key).where(
                        _conversations.c.updated_at < _stamp(older_than)
                    )
                )
            ).all()
            await self._delete_keys(connection, stale)
            return len(stale)

    @staticmethod
    async def _delete_keys(connection: AsyncConnection, keys: Sequence[str]) -> None:
        for start in range(0, len(keys), 500):  # stay under SQLite's variable limit
            chunk = list(keys[start : start + 500])
            for table in (*_KEYED, _conversations):
                await connection.execute(delete(table).where(table.c.key.in_(chunk)))
