import asyncio

import pytest
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.entrypoints.lifespan import shutdown, startup
from coolhunter_api.platform.settings import Settings
from dependency_injector import providers


class Recorder:
    def __init__(self, name, log, fail=False):
        self.name, self.log, self.fail = name, log, fail

    async def aclose(self):
        self.log.append(self.name)
        if self.fail:
            raise OSError(self.name)

    close = aclose

    async def start(self):
        self.log.append(f"start-{self.name}")
        if self.fail:
            raise OSError("start")


@pytest.fixture
def container(clean_env, tmp_path):
    c = ApplicationContainer()
    c.platform.settings.override(
        Settings(_env_file=None, database_url="postgresql://u:p@db.invalid/db")
    )
    return c


def test_shutdown_never_builds_unresolved_clients(container, monkeypatch):
    built = []
    monkeypatch.setattr(
        "coolhunter_api.infrastructure.container.httpx.AsyncClient",
        lambda **k: built.append(1),
    )

    asyncio.run(shutdown(container))

    assert built == []


def test_shutdown_closes_everything_even_when_one_close_fails(container):
    log = []
    closers = container.adapters.closers()
    closers.extend(
        [
            Recorder("redis", log).aclose,
            Recorder("quota", log, True).close,
            Recorder("http", log).aclose,
        ]
    )

    with pytest.raises(OSError, match="quota"):
        asyncio.run(shutdown(container))

    assert log == ["http", "quota", "redis"]


def test_several_failures_raise_a_group_and_double_shutdown_is_safe(container):
    log = []
    container.adapters.closers().extend(
        [Recorder("a", log, True).aclose, Recorder("b", log, True).aclose]
    )

    with pytest.raises(ExceptionGroup) as raised:
        asyncio.run(shutdown(container))
    assert len(raised.value.exceptions) == 2
    asyncio.run(shutdown(container))
    assert log == ["b", "a"]


def test_resolved_clients_are_registered_and_closed_once(container):
    container.adapters.http_client()
    container.adapters.redis_client()

    assert len(container.adapters.closers()) == 2
    asyncio.run(shutdown(container))
    asyncio.run(shutdown(container))
    assert container.adapters.closers() == []


def test_failing_startup_closes_what_it_opened(container):
    log = []

    def unreachable():
        raise OSError("start")

    container.adapters.conversation_store.override(providers.Callable(unreachable))
    container.adapters.closers().append(Recorder("earlier", log).aclose)

    with pytest.raises(OSError, match="start"):
        asyncio.run(startup(container))

    assert log == ["earlier"]


def test_startup_without_a_database_url_says_so(clean_env):
    c = ApplicationContainer()
    c.platform.settings.override(Settings(_env_file=None))

    with pytest.raises(RuntimeError, match="COOLHUNTER_DATABASE_URL"):
        asyncio.run(startup(c))


def _purge_task_running():
    return any(
        t.get_coro().__name__ == "_purge_daily" and not t.done()
        for t in asyncio.all_tasks()
    )


def test_startup_purges_now_and_daily_and_shuts_down_in_order(container, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from coolhunter_api.entrypoints import lifespan
    from coolhunter_api.testing import FakeClock

    monkeypatch.setattr(lifespan, "_PURGE_INTERVAL_SECONDS", 0.001)
    now = datetime(2026, 12, 5, tzinfo=UTC)
    log, purged = [], []
    second_purge = asyncio.Event

    class Store(Recorder):
        async def purge(self, older_than):
            purged.append(older_than)
            if len(purged) == 2:
                self.event.set()
            return 0

    container.platform.clock.override(providers.Object(FakeClock(now)))
    container.adapters.quota_store.override(providers.Object(Recorder("q", log)))
    store = Store("conv", log)
    container.adapters.conversation_store.override(providers.Object(store))

    async def earlier():
        log.append(f"earlier(purge task running={_purge_task_running()})")

    container.adapters.closers().append(earlier)

    async def scenario():
        store.event = second_purge()
        await startup(container)
        await asyncio.wait_for(store.event.wait(), 5)
        await shutdown(container)
        seen = len(purged)
        await asyncio.sleep(0.02)
        return seen, len(purged)

    seen, after = asyncio.run(scenario())

    assert after == seen  # the loop stopped with shutdown
    assert purged[0] == now - timedelta(days=30)
    # the purge task is cancelled before what was opened earlier
    assert log == ["earlier(purge task running=False)"]
    assert container.adapters.closers() == []


def test_cancelling_shutdown_itself_is_not_swallowed(container):
    from coolhunter_api.entrypoints import lifespan

    async def scenario():
        task = asyncio.create_task(asyncio.sleep(60))
        stop = lifespan._stop(task)
        closing = asyncio.create_task(stop())
        await asyncio.sleep(0)
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        return task.cancelled()

    assert asyncio.run(scenario())


def test_a_failing_purge_does_not_stop_startup(container):
    log = []

    class Failing(Recorder):
        async def purge(self, older_than):
            raise OSError("disk")

    container.adapters.quota_store.override(providers.Object(Recorder("q", log)))
    container.adapters.conversation_store.override(
        providers.Object(Failing("conv", log))
    )

    async def scenario():
        await startup(container)
        await asyncio.sleep(0.02)
        await shutdown(container)

    asyncio.run(scenario())
    assert container.adapters.closers() == []
