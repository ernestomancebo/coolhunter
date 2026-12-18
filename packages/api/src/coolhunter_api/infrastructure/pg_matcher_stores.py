"""The matcher's QuotaStore and ConversationStore on Postgres (ADR 0018).

Chat rows are keyed by the HMAC of the Keiki conversation id (ADR 0007, 0009),
never the raw id. The quota rows are keyed by period ("2026-12"), which names no
one. Nothing here holds image or crop bytes. The tables come from the Alembic
migrations (packages/api/migrations), never from create_all.

Every conversation write starts by upserting the conversation row, which takes a
row lock held to the end of the transaction, so writers on one conversation take
turns and read-then-write steps stay atomic. No session state is used, so the
stores work behind Neon's PgBouncer in transaction mode (ADR 0015).
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from coolhunter_api.application.ports import MAX_STORED_MESSAGES, ConversationState
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.infrastructure.pg_stores import transaction

__all__ = ["SqlConversationStore", "SqlQuotaStore", "metadata"]

metadata = MetaData()

matcher_quota = Table(
    "matcher_quota",
    metadata,
    Column("period", Text, primary_key=True),
    Column("used", Integer, nullable=False),
)

matcher_conversations = Table(
    "matcher_conversations",
    metadata,
    Column("conversation_key", Text, primary_key=True),
    Column("session", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
# the purge sweep
Index("matcher_conversations_by_activity", matcher_conversations.c.updated_at)


def _owned(name: str, *columns: Column, key_is_primary: bool = True) -> Table:
    """A table of rows that belong to one conversation and go with it."""
    return Table(
        name,
        metadata,
        Column(
            "conversation_key",
            Text,
            ForeignKey(matcher_conversations.c.conversation_key, ondelete="CASCADE"),
            primary_key=key_is_primary,
            nullable=False,
        ),
        *columns,
    )


matcher_garments = _owned(
    "matcher_garments",
    Column("id", Integer, primary_key=True),
    Column("person_label", Text, nullable=False),
    Column("class_name", Text, nullable=False),
    Column("description", Text),
    Column("status", Text, nullable=False),
    Column("listing_ids", JSONB, nullable=False),
)
matcher_listings = _owned(
    "matcher_listings",
    Column("id", Text, primary_key=True),
    Column("garment_id", Integer),
    Column("title", Text, nullable=False),
    Column("price", Numeric),
    Column("currency", Text),
    Column("merchant", Text),
    Column("link", Text, nullable=False),
    Column("rank", Integer, nullable=False),
    Column("score", Float),
)
matcher_messages = _owned(
    "matcher_messages",
    # arrival order, and the order the newest are kept in
    Column("seq", BigInteger, Identity(), primary_key=True),
    Column("session", Integer, nullable=False),
    Column("role", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    key_is_primary=False,
)
Index(
    "matcher_messages_in_order",
    matcher_messages.c.conversation_key,
    matcher_messages.c.seq,
)
matcher_corrections = _owned(
    "matcher_corrections",
    Column("seq", BigInteger, Identity(), primary_key=True),
    Column("garment_id", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    key_is_primary=False,
)
Index(
    "matcher_corrections_in_order",
    matcher_corrections.c.conversation_key,
    matcher_corrections.c.seq,
)
matcher_budgets = _owned(
    "matcher_budgets",
    Column("garment_id", Integer),
    Column("band_index", Integer),
    Column("max_price", Numeric),
)


class SqlQuotaStore:
    """Capped counters per period. The table holds period counts only, never photo data."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def reserve(self, period: str, wanted: int, limit: int) -> int:
        if wanted <= 0:
            return 0
        limit = max(limit, 0)
        async with transaction(self._engine, "quota reserve") as connection:
            await connection.execute(
                insert(matcher_quota)
                .values(period=period, used=0)
                .on_conflict_do_nothing()
            )
            # the row lock makes read-then-add atomic across tasks and processes
            used = await connection.scalar(
                select(matcher_quota.c.used)
                .where(matcher_quota.c.period == period)
                .with_for_update()
            )
            granted = min(wanted, max(limit - (used or 0), 0))
            if granted:
                await connection.execute(
                    update(matcher_quota)
                    .where(matcher_quota.c.period == period)
                    .values(used=matcher_quota.c.used + granted)
                )
        return granted


def _utc(moment: datetime) -> datetime:
    """Aware UTC; a naive time is taken as UTC."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _listing_row(
    key: str, garment_id: int | None, listing: StoredListing
) -> dict[str, object]:
    return {
        "conversation_key": key,
        "id": listing.id,
        "garment_id": garment_id,
        "title": listing.title,
        "price": listing.price,
        "currency": listing.currency,
        "merchant": listing.merchant,
        "link": listing.link,
        "rank": listing.rank,
        "score": listing.score,
    }


class SqlConversationStore:
    """Chat memory per hashed Conversation id. Never holds image or crop bytes."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @staticmethod
    async def _touch(
        connection: AsyncConnection, key: str, at: datetime, *, new_session: bool
    ) -> int:
        """Create the conversation if new, bump updated_at, return the session.

        A new session adds one (a new conversation starts at 1). updated_at never
        moves backwards: a late write must not make a live chat look stale.
        """
        stamp = _utc(at)
        changes: dict[str, object] = {
            "updated_at": func.greatest(matcher_conversations.c.updated_at, stamp)
        }
        if new_session:
            changes["session"] = matcher_conversations.c.session + 1
        session = await connection.scalar(
            insert(matcher_conversations)
            .values(
                conversation_key=key,
                session=1 if new_session else 0,
                updated_at=stamp,
            )
            .on_conflict_do_update(
                index_elements=[matcher_conversations.c.conversation_key],
                set_=changes,
            )
            .returning(matcher_conversations.c.session)
        )
        return int(session)

    async def load(
        self, conversation_key: str, message_limit: int = 20
    ) -> ConversationState | None:
        key = conversation_key
        async with transaction(self._engine, "matcher load") as connection:
            # one snapshot for every read below
            await connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
            )
            head = (
                await connection.execute(
                    select(matcher_conversations).where(
                        matcher_conversations.c.conversation_key == key
                    )
                )
            ).one_or_none()
            if head is None:
                return None
            garment_rows = (
                await connection.execute(
                    select(matcher_garments)
                    .where(matcher_garments.c.conversation_key == key)
                    .order_by(matcher_garments.c.id)
                )
            ).all()
            listing_rows = (
                await connection.execute(
                    select(matcher_listings).where(
                        matcher_listings.c.conversation_key == key
                    )
                )
            ).all()
            message_rows = (
                await connection.execute(
                    select(matcher_messages)
                    .where(matcher_messages.c.conversation_key == key)
                    .order_by(matcher_messages.c.seq.desc())
                    .limit(max(message_limit, 0))
                )
            ).all()
            correction_rows = (
                await connection.execute(
                    select(matcher_corrections)
                    .where(matcher_corrections.c.conversation_key == key)
                    .order_by(matcher_corrections.c.seq)
                )
            ).all()
            budget_row = (
                await connection.execute(
                    select(matcher_budgets).where(
                        matcher_budgets.c.conversation_key == key
                    )
                )
            ).one_or_none()
        return ConversationState(
            session=head.session,
            garments=tuple(
                StoredGarment(
                    id=row.id,
                    person_label=row.person_label,
                    class_name=row.class_name,
                    description=row.description,
                    status=row.status,
                    listing_ids=tuple(row.listing_ids),
                )
                for row in garment_rows
            ),
            listings={
                row.id: StoredListing(
                    id=row.id,
                    title=row.title,
                    price=row.price,
                    currency=row.currency,
                    merchant=row.merchant,
                    link=row.link,
                    rank=row.rank,
                    score=row.score,
                )
                for row in listing_rows
            },
            messages=tuple(
                ChatMessage(role=row.role, text=row.text, at=_utc(row.at))
                for row in reversed(message_rows)
            ),
            corrections=tuple(
                Correction(garment_id=row.garment_id, text=row.text, at=_utc(row.at))
                for row in correction_rows
            ),
            budget=None
            if budget_row is None
            else Budget(
                garment_id=budget_row.garment_id,
                band_index=budget_row.band_index,
                max_price=budget_row.max_price,
            ),
            updated_at=_utc(head.updated_at),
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
        async with transaction(self._engine, "matcher start_session") as connection:
            await self._touch(connection, key, at, new_session=True)
            for table in (
                matcher_garments,
                matcher_listings,
                matcher_corrections,
                matcher_budgets,
            ):
                await connection.execute(
                    delete(table).where(table.c.conversation_key == key)
                )
            if garments:
                await connection.execute(
                    insert(matcher_garments),
                    [
                        {
                            "conversation_key": key,
                            "id": g.id,
                            "person_label": g.person_label,
                            "class_name": g.class_name,
                            "description": g.description,
                            "status": g.status,
                            "listing_ids": list(g.listing_ids),
                        }
                        for g in garments
                    ],
                )
            if listings:
                await connection.execute(
                    insert(matcher_listings),
                    [_listing_row(key, owner.get(x.id), x) for x in listings],
                )

    async def append_message(self, conversation_key: str, message: ChatMessage) -> None:
        key = conversation_key
        async with transaction(self._engine, "matcher append_message") as connection:
            session = await self._touch(connection, key, message.at, new_session=False)
            await connection.execute(
                insert(matcher_messages).values(
                    conversation_key=key,
                    session=session,
                    role=message.role,
                    text=message.text,
                    at=_utc(message.at),
                )
            )
            newest = (
                select(matcher_messages.c.seq)
                .where(matcher_messages.c.conversation_key == key)
                .order_by(matcher_messages.c.seq.desc())
                .limit(MAX_STORED_MESSAGES)
            )
            await connection.execute(
                delete(matcher_messages).where(
                    matcher_messages.c.conversation_key == key,
                    matcher_messages.c.seq.not_in(newest),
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
        async with transaction(self._engine, "matcher save_listings") as connection:
            await self._touch(connection, key, at, new_session=False)
            await connection.execute(
                delete(matcher_listings).where(
                    matcher_listings.c.conversation_key == key,
                    matcher_listings.c.garment_id == garment_id,
                )
            )
            if listings:
                await connection.execute(
                    insert(matcher_listings),
                    [_listing_row(key, garment_id, x) for x in listings],
                )
            await connection.execute(
                update(matcher_garments)
                .where(
                    matcher_garments.c.conversation_key == key,
                    matcher_garments.c.id == garment_id,
                )
                .values(status=status, listing_ids=[x.id for x in listings])
            )

    async def set_budget(
        self, conversation_key: str, budget: Budget, at: datetime
    ) -> None:
        key = conversation_key
        async with transaction(self._engine, "matcher set_budget") as connection:
            await self._touch(connection, key, at, new_session=False)
            values = {
                "garment_id": budget.garment_id,
                "band_index": budget.band_index,
                "max_price": budget.max_price,
            }
            await connection.execute(
                insert(matcher_budgets)
                .values(conversation_key=key, **values)
                .on_conflict_do_update(
                    index_elements=[matcher_budgets.c.conversation_key], set_=values
                )
            )

    async def add_correction(
        self, conversation_key: str, correction: Correction
    ) -> None:
        key = conversation_key
        async with transaction(self._engine, "matcher add_correction") as connection:
            await self._touch(connection, key, correction.at, new_session=False)
            await connection.execute(
                insert(matcher_corrections).values(
                    conversation_key=key,
                    garment_id=correction.garment_id,
                    text=correction.text,
                    at=_utc(correction.at),
                )
            )

    async def forget(self, conversation_key: str) -> None:
        # the rows of every other table go with it (ON DELETE CASCADE)
        async with transaction(self._engine, "matcher forget") as connection:
            await connection.execute(
                delete(matcher_conversations).where(
                    matcher_conversations.c.conversation_key == conversation_key
                )
            )

    async def purge(self, older_than: datetime) -> int:
        async with transaction(self._engine, "matcher purge") as connection:
            removed = await connection.scalars(
                delete(matcher_conversations)
                .where(matcher_conversations.c.updated_at < _utc(older_than))
                .returning(matcher_conversations.c.conversation_key)
            )
            return len(removed.all())
