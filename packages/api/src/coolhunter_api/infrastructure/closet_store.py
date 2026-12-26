"""The closet store on Postgres: garments and each person's closet settings.

Every query made for a person filters on their user_key, so another's garment
reads as unknown. The garment record is JSONB written from the domain model and
validated back on load; `reading` is copied beside it for the queries. The tables
come from the Alembic migrations (packages/api/migrations), never from create_all.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    delete,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from coolhunter_api.application.ports import Claim, ClaimResult, ClosetSettings
from coolhunter_api.domain.closet import Garment
from coolhunter_api.infrastructure.pg_stores import _transaction
from coolhunter_api.platform.errors import (
    ClosetFull,
    DailyLimitReached,
    GarmentNotFound,
    UpstreamError,
)

# Apart from pg_stores' metadata, which the first migration is checked against.
metadata = MetaData()
closet_garments = Table(
    "closet_garments",
    metadata,
    Column("id", Text, primary_key=True),
    Column("user_key", Text, nullable=False),
    Column("reading", Text, nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("garment", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("queued_at", DateTime(timezone=True)),
    Column("claimed_at", DateTime(timezone=True)),
)
closet_settings = Table(
    "closet_settings",
    metadata,
    Column("user_key", Text, primary_key=True),
    Column("settings", JSONB, nullable=False),
    # the day `reserved_count` counts; deleting a garment does not lower it
    Column("reserved_on", Date),
    Column("reserved_count", Integer, nullable=False, server_default=text("0")),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
Index(
    "closet_garments_by_user", closet_garments.c.user_key, closet_garments.c.created_at
)
Index(
    "closet_garments_by_reading",
    closet_garments.c.reading,
    closet_garments.c.queued_at,
)

_PERSON_LOCK_NAMESPACE = "coolhunter.closet:"
# one for everyone; no user_key makes the same string
_CLAIM_LOCK = "coolhunter.closet-claim"
_UNFINISHED = ("reserved", "queued")
_OLDEST_FIRST = (closet_garments.c.created_at, closet_garments.c.id)
# since when an unfinished garment has been waiting
_WAITING_SINCE = func.coalesce(
    closet_garments.c.queued_at, closet_garments.c.created_at
)


async def _lock(connection: AsyncConnection, key: str) -> None:
    """A transaction-scoped advisory lock; Postgres frees it when the transaction ends."""
    await connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
    )


def _load[M: BaseModel](model: type[M], document: Any) -> M:
    try:
        return model.model_validate(document)
    except ValidationError:
        # a ValidationError quotes its input, which here is the person's record
        raise UpstreamError("") from None


def _owned(user_key: str, ids: Sequence[str]):
    """The person's rows among `ids`, locked in id order so two writers never
    wait on each other in a circle."""
    return (
        select(
            closet_garments.c.id,
            closet_garments.c.garment,
            _WAITING_SINCE.label("waiting_since"),
        )
        .where(closet_garments.c.user_key == user_key, closet_garments.c.id.in_(ids))
        .order_by(closet_garments.c.id)
        .with_for_update()
    )


async def _write(
    connection: AsyncConnection, garment_id: str, garment: Garment, **more
):
    await connection.execute(
        update(closet_garments)
        .where(closet_garments.c.id == garment_id)
        .values(
            garment=garment.model_dump(mode="json"), reading=garment.reading, **more
        )
    )


class SqlClosetStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def reserve(
        self,
        user_key: str,
        garments: Sequence[Garment],
        today: date,
        *,
        daily: int,
        closet: int,
        replaces: str | None = None,
        carry: Callable[[Garment, Garment], Garment] | None = None,
    ) -> None:
        if replaces is not None and len(garments) != 1:
            raise ValueError("a retake replaces one garment with one")
        if carry is not None and replaces is None:
            raise ValueError("there is nothing to carry over without a retake")
        async with _transaction(self._engine, "closet reserve") as connection:
            await _lock(connection, _PERSON_LOCK_NAMESPACE + user_key)
            others = closet_garments.c.user_key == user_key
            if replaces is not None:
                # the row stays locked until the delete below commits
                found = await connection.execute(_owned(user_key, [replaces]))
                old = found.one_or_none()
                if old is None:
                    raise GarmentNotFound("no such garment")
                if carry is not None:
                    carried = carry(_load(Garment, old.garment), garments[0])
                    if carried.id != garments[0].id:
                        raise ValueError("carry must keep the new garment's id")
                    garments = [carried]
                others &= closet_garments.c.id != replaces
            row = (
                await connection.execute(
                    select(
                        closet_settings.c.reserved_on, closet_settings.c.reserved_count
                    ).where(closet_settings.c.user_key == user_key)
                )
            ).one_or_none()
            used = row.reserved_count if row and row.reserved_on == today else 0
            if used + len(garments) > daily:
                raise DailyLimitReached("no more photos today")
            held = await connection.scalar(
                select(func.count()).select_from(closet_garments).where(others)
            )
            if held + len(garments) > closet:
                raise ClosetFull("the closet is full")
            if not garments:
                return
            if replaces is not None:
                await connection.execute(
                    delete(closet_garments).where(
                        closet_garments.c.user_key == user_key,
                        closet_garments.c.id == replaces,
                    )
                )
            await connection.execute(
                insert(closet_garments),
                [
                    {
                        "id": garment.id,
                        "user_key": user_key,
                        "reading": garment.reading,
                        "garment": garment.model_dump(mode="json"),
                        "created_at": garment.created_at,
                    }
                    for garment in garments
                ],
            )
            count = {"reserved_on": today, "reserved_count": used + len(garments)}
            await connection.execute(
                insert(closet_settings)
                .values(user_key=user_key, settings={}, updated_at=func.now(), **count)
                .on_conflict_do_update(
                    index_elements=[closet_settings.c.user_key],
                    set_={**count, "updated_at": func.now()},
                )
            )

    async def garments(self, user_key: str) -> tuple[Garment, ...]:
        async with _transaction(self._engine, "closet list") as connection:
            documents = await connection.scalars(
                select(closet_garments.c.garment)
                .where(closet_garments.c.user_key == user_key)
                .order_by(*_OLDEST_FIRST)
            )
            stored = documents.all()
        return tuple(_load(Garment, document) for document in stored)

    async def garment(self, user_key: str, garment_id: str) -> Garment:
        async with _transaction(self._engine, "closet get") as connection:
            stored = await connection.scalar(
                select(closet_garments.c.garment).where(
                    closet_garments.c.user_key == user_key,
                    closet_garments.c.id == garment_id,
                )
            )
        if stored is None:
            raise GarmentNotFound("no such garment")
        return _load(Garment, stored)

    async def mutate(
        self, user_key: str, changes: Mapping[str, Callable[[Garment], Garment]]
    ) -> tuple[Garment, ...]:
        async with _transaction(self._engine, "closet mutate") as connection:
            rows = await connection.execute(_owned(user_key, list(changes)))
            stored = {row.id: row.garment for row in rows}
            if len(stored) < len(changes):
                raise GarmentNotFound("no such garment")
            changed = []
            for garment_id, change in changes.items():
                current = _load(Garment, stored[garment_id])
                garment = change(current)
                if garment != current:
                    await _write(connection, garment_id, garment)
                changed.append(garment)
        return tuple(changed)

    async def mark_queued(
        self,
        user_key: str,
        ids: Sequence[str],
        now: datetime,
        stuck_after: timedelta,
    ) -> tuple[str, ...]:
        wanted = list(dict.fromkeys(ids))
        async with _transaction(self._engine, "closet queue") as connection:
            result = await connection.execute(_owned(user_key, wanted))
            rows = {row.id: row for row in result}
            if len(rows) < len(wanted):
                raise GarmentNotFound("no such garment")
            queued = []
            for garment_id in wanted:
                row = rows[garment_id]
                garment = _load(Garment, row.garment)
                if garment.reading == "reserved" or (
                    garment.reading == "queued"
                    and row.waiting_since < now - stuck_after
                ):
                    garment = garment.model_copy(update={"reading": "queued"})
                    await _write(
                        connection, garment_id, garment, queued_at=now, attempts=0
                    )
                    queued.append(garment_id)
        return tuple(queued)

    async def stuck(self, user_key: str, before: datetime) -> frozenset[str]:
        async with _transaction(self._engine, "closet stuck") as connection:
            ids = await connection.scalars(
                select(closet_garments.c.id).where(
                    closet_garments.c.user_key == user_key,
                    closet_garments.c.reading == "queued",
                    _WAITING_SINCE < before,
                )
            )
            return frozenset(ids.all())

    async def claim(
        self, garment_id: str, now: datetime, *, lease: timedelta, at_once: int
    ) -> ClaimResult:
        lapsed = now - lease
        async with _transaction(self._engine, "closet claim") as connection:
            # every claim waits here, so the count below cannot be passed
            await _lock(connection, _CLAIM_LOCK)
            row = (
                await connection.execute(
                    select(closet_garments)
                    .where(closet_garments.c.id == garment_id)
                    .with_for_update()
                )
            ).one_or_none()
            if row is None or row.reading != "queued":
                return "gone"
            if row.claimed_at is not None and row.claimed_at > lapsed:
                return "busy"
            live = await connection.scalar(
                select(func.count())
                .select_from(closet_garments)
                .where(closet_garments.c.claimed_at > lapsed)
            )
            if live >= at_once:
                return "busy"
            attempt = row.attempts + 1
            await connection.execute(
                update(closet_garments)
                .where(closet_garments.c.id == garment_id)
                .values(claimed_at=now, attempts=attempt)
            )
        return Claim(
            user_key=row.user_key,
            garment=_load(Garment, row.garment),
            attempt=attempt,
        )

    async def release(self, garment_id: str) -> None:
        async with _transaction(self._engine, "closet release") as connection:
            await connection.execute(
                update(closet_garments)
                .where(closet_garments.c.id == garment_id)
                .values(claimed_at=None)
            )

    async def delete(self, user_key: str, garment_id: str) -> None:
        async with _transaction(self._engine, "closet delete") as connection:
            result = await connection.execute(
                delete(closet_garments).where(
                    closet_garments.c.user_key == user_key,
                    closet_garments.c.id == garment_id,
                )
            )
        if not result.rowcount:
            raise GarmentNotFound("no such garment")

    async def settings(self, user_key: str) -> ClosetSettings:
        async with _transaction(self._engine, "closet settings load") as connection:
            stored = await connection.scalar(
                select(closet_settings.c.settings).where(
                    closet_settings.c.user_key == user_key
                )
            )
        return ClosetSettings() if stored is None else _load(ClosetSettings, stored)

    async def change_settings(
        self, user_key: str, change: Callable[[ClosetSettings], ClosetSettings]
    ) -> ClosetSettings:
        async with _transaction(self._engine, "closet settings change") as connection:
            await _lock(connection, _PERSON_LOCK_NAMESPACE + user_key)
            stored = await connection.scalar(
                select(closet_settings.c.settings).where(
                    closet_settings.c.user_key == user_key
                )
            )
            settings = change(
                ClosetSettings() if stored is None else _load(ClosetSettings, stored)
            )
            document = settings.model_dump(mode="json")
            await connection.execute(
                insert(closet_settings)
                .values(user_key=user_key, settings=document, updated_at=func.now())
                .on_conflict_do_update(
                    index_elements=[closet_settings.c.user_key],
                    set_={"settings": document, "updated_at": func.now()},
                )
            )
        return settings

    async def stale(self, before: datetime) -> tuple[tuple[str, Garment], ...]:
        async with _transaction(self._engine, "closet stale") as connection:
            result = await connection.execute(
                select(closet_garments.c.user_key, closet_garments.c.garment)
                .where(
                    closet_garments.c.reading.in_(_UNFINISHED),
                    or_(
                        closet_garments.c.queued_at < before,
                        closet_garments.c.queued_at.is_(None)
                        & (closet_garments.c.created_at < before),
                    ),
                )
                .order_by(*_OLDEST_FIRST)
            )
            rows = result.all()
        return tuple((row.user_key, _load(Garment, row.garment)) for row in rows)

    async def existing(self, ids: Sequence[str]) -> frozenset[str]:
        async with _transaction(self._engine, "closet existing") as connection:
            found = await connection.scalars(
                select(closet_garments.c.id).where(closet_garments.c.id.in_(list(ids)))
            )
            return frozenset(found.all())

    async def forget(self, user_key: str) -> None:
        async with _transaction(self._engine, "closet forget") as connection:
            await _lock(connection, _PERSON_LOCK_NAMESPACE + user_key)
            await connection.execute(
                delete(closet_garments).where(closet_garments.c.user_key == user_key)
            )
            # the row stays for reserved_on and reserved_count
            await connection.execute(
                update(closet_settings)
                .where(closet_settings.c.user_key == user_key)
                .values(settings={}, updated_at=func.now())
            )

    async def purge_settings(self, today: date) -> int:
        # one statement: a row a reservation is counting on is judged as it commits
        async with _transaction(self._engine, "closet purge settings") as connection:
            result = await connection.execute(
                delete(closet_settings).where(
                    closet_settings.c.settings == {},
                    or_(
                        closet_settings.c.reserved_on.is_(None),
                        closet_settings.c.reserved_on < today,
                    ),
                )
            )
        return result.rowcount
