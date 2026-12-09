"""Start and stop the shared resources the container owns.

`adapters.closers` lists the close callables of what was really built (the httpx and
Redis clients register themselves when first resolved; `startup` registers the quota
store), so `shutdown` closes only those, newest first, attempts every close even when
one fails, and is safe to call twice. Resources replaced by overrides are not
registered: whoever supplied them closes them.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta

from coolhunter_api.container import ApplicationContainer

logger = logging.getLogger(__name__)

_PURGE_INTERVAL_SECONDS = 24 * 60 * 60


async def _purge_once(container: ApplicationContainer) -> None:
    settings = container.platform.settings()
    cutoff = container.platform.clock().now() - timedelta(
        days=settings.conversation_retention_days
    )
    removed = await container.adapters.conversation_store().purge(cutoff)
    logger.info("purged %d stale conversations", removed)


async def _purge_daily(container: ApplicationContainer) -> None:
    # A failed purge is logged and retried at the next tick; it never stops the loop.
    while True:
        try:
            await _purge_once(container)
        except Exception as error:  # noqa: BLE001
            logger.warning("conversation purge failed: %s", type(error).__name__)
        await asyncio.sleep(_PURGE_INTERVAL_SECONDS)


def _stop(task: asyncio.Task[None]):
    async def stop() -> None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            # Only the task's own cancellation is absorbed; cancelling shutdown itself goes on.
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise

    return stop


async def startup(container: ApplicationContainer) -> None:
    try:
        store = container.adapters.quota_store()
        container.adapters.closers().append(store.close)
        await store.start()
        conversations = container.adapters.conversation_store()
        container.adapters.closers().append(conversations.close)
        await conversations.start()
        # Purge once now, then every 24 h; the task is cancelled before the store closes.
        task = asyncio.create_task(_purge_daily(container))
        container.adapters.closers().append(_stop(task))
    except BaseException:
        # Undo whatever was already opened; the startup error is the one to report.
        with suppress(Exception):
            await shutdown(container)
        raise


async def shutdown(container: ApplicationContainer) -> None:
    await close_all(container.adapters.closers())


async def close_all(closers: list[Callable[[], Awaitable[object]]]) -> None:
    """Close newest first, trying every one; raise what failed afterwards."""
    errors: list[Exception] = []
    while closers:
        close = closers.pop()
        try:
            await close()
        except Exception as error:  # noqa: BLE001 - keep closing, raise afterwards
            errors.append(error)
    if len(errors) == 1:
        raise errors[0]
    if errors:
        raise ExceptionGroup("closing resources failed", errors)
