import asyncio

import fakeredis
import pytest
from coolhunter_api.application.describe_people import DescribePeople
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.entrypoints.lifespan import shutdown, startup
from coolhunter_api.infrastructure.person_crop import PillowPersonCropper
from coolhunter_api.infrastructure.person_describer import LangChainPersonDescriber
from coolhunter_api.infrastructure.pg_matcher_stores import SqlQuotaStore
from coolhunter_api.platform.settings import Settings
from dependency_injector import providers
from pydantic import SecretStr

KEY = "test-key-0123"
DATABASE_URL = "postgresql://u:p@db.invalid/db"
REDIS_URL = "redis://:hunter2@redis.internal:6379/3"
USE_CASES = (
    "find_garments",
    "describe_garment",
    "describe_people",
    "search_listings",
    "refine_listings",
    "search_budget",
    "match_outfit",
)


@pytest.fixture
def loads(clean_env, monkeypatch):
    """Record any model load; building the container must not trigger one."""
    import coolhunter_core.embedders as core_embedders
    import ultralytics

    calls = []
    monkeypatch.setattr(ultralytics, "YOLO", lambda *a, **k: calls.append("yolo"))
    monkeypatch.setattr(
        core_embedders, "load_embedder", lambda *a, **k: calls.append("embedder")
    )
    return calls


_DEFAULT = object()


def _container(tmp_path, serpapi_key=_DEFAULT):
    if serpapi_key is _DEFAULT:
        serpapi_key = SecretStr(KEY)
    container = ApplicationContainer()
    container.platform.settings.override(
        Settings(
            _env_file=None,
            database_url=DATABASE_URL,
            serpapi_key=serpapi_key,
            redis_url=REDIS_URL,
        )
    )
    container.adapters.redis_client.override(
        providers.Object(fakeredis.FakeAsyncRedis())
    )
    return container


def test_every_use_case_resolves_without_loading_a_model(tmp_path, loads):
    container = _container(tmp_path)

    for name in USE_CASES:
        assert getattr(container, name)() is not None
    assert container.adapters.finder() is container.adapters.finder()
    assert loads == []


def test_versions_are_populated(tmp_path, loads):
    versions = _container(tmp_path).versions()

    assert versions.segmenter == "segmenter.pt+yolo11n-seg.pt"
    assert [name for name, _ in versions.embedders] == ["dinov2", "fashionclip"]
    assert versions.vlm_model == "gemma3:12b"
    assert versions.search_engine == "google_shopping"


def test_versions_contains_no_secrets(tmp_path, loads):
    payload = _container(tmp_path).versions().model_dump_json()

    assert KEY not in payload
    assert "hunter2" not in payload
    assert "redis" not in payload


def test_missing_serpapi_key_fails_with_a_clear_message(tmp_path, loads):
    container = _container(tmp_path, serpapi_key=None)

    assert container.adapters.finder() is not None  # other adapters still resolve
    with pytest.raises(
        RuntimeError, match="COOLHUNTER_SERPAPI_KEY is not set"
    ) as raised:
        container.adapters.shopping_search()
    assert KEY not in str(raised.value)


def test_lazy_models_load_on_first_use(tmp_path, loads):
    container = _container(tmp_path)

    embedders = container.adapters.embedders()
    assert loads == []
    asyncio.run(embedders[0]._ensure_model())
    assert loads == ["embedder"]


def test_startup_and_shutdown_manage_the_resources(tmp_path, loads, monkeypatch):
    async def idle(container):
        await asyncio.sleep(3600)

    monkeypatch.setattr("coolhunter_api.entrypoints.lifespan._purge_daily", idle)
    container = _container(tmp_path)
    store = container.adapters.quota_store()
    assert isinstance(store, SqlQuotaStore)
    assert store._engine is container.adapters.engine()

    async def scenario():
        await startup(container)
        # the engine and the purge task, closed newest first
        assert len(container.adapters.closers()) == 2
        await shutdown(container)
        assert container.adapters.closers() == []

    asyncio.run(scenario())


def test_the_redis_client_has_socket_timeouts(tmp_path, loads):
    container = ApplicationContainer()
    container.platform.settings.override(
        Settings(
            _env_file=None,
            database_url=DATABASE_URL,
        )
    )
    client = container.adapters.redis_client()
    kwargs = client.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] == 2
    assert kwargs["socket_connect_timeout"] == 2
    asyncio.run(shutdown(container))


def test_match_outfit_gets_the_person_path_only_when_enabled(tmp_path, loads):
    off = _container(tmp_path)
    assert off.match_outfit()._describe_people is None

    on = _container(tmp_path)
    settings = on.platform.settings()
    on.platform.settings.override(
        settings.model_copy(update={"person_describer_enabled": True})
    )
    assert isinstance(on.match_outfit()._describe_people, DescribePeople)
    assert isinstance(on.adapters.person_describer(), LangChainPersonDescriber)
    assert isinstance(on.adapters.person_cropper(), PillowPersonCropper)
    assert on.adapters.person_describer().model_id == "gemma3:12b"
    assert loads == []


def test_the_chat_agent_is_built_from_the_settings_without_a_call(tmp_path, loads):
    from coolhunter_api.application.ports import ChatAgent
    from coolhunter_api.infrastructure.chat_agent import LangGraphChatAgent

    container = _container(tmp_path)
    agent = container.adapters.chat_agent()
    assert isinstance(agent, LangGraphChatAgent)
    assert isinstance(agent, ChatAgent)
    assert container.adapters.chat_agent() is agent
    assert loads == []
