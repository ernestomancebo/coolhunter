"""Adapter providers. The real adapters are the defaults; tests override any slot with a fake.

Resolving a provider never loads a model or touches the network: the YOLO weights and the
embedders load on first use (startup does not warm them), and the Redis and httpx
clients connect lazily.
"""

from typing import Any

import httpx
from dependency_injector import containers, providers
from pydantic import SecretStr
from redis.asyncio import Redis

from coolhunter_api.infrastructure.chat_agent import LangGraphChatAgent
from coolhunter_api.infrastructure.conversation_store import SqliteConversationStore
from coolhunter_api.infrastructure.core_finder import CoreGarmentFinder
from coolhunter_api.infrastructure.describer import LangChainDescriber
from coolhunter_api.infrastructure.embedders import CoreEmbedder
from coolhunter_api.infrastructure.facts_agent import GatewayFactsAgent
from coolhunter_api.infrastructure.gateway_intent import GatewayIntentReader
from coolhunter_api.infrastructure.gateway_llm import GatewayChats
from coolhunter_api.infrastructure.keiki import KeikiClient
from coolhunter_api.infrastructure.lazy_yolo import LazyYolo
from coolhunter_api.infrastructure.person_crop import PillowPersonCropper
from coolhunter_api.infrastructure.person_describer import LangChainPersonDescriber
from coolhunter_api.infrastructure.quota import SqliteQuotaStore
from coolhunter_api.infrastructure.redis_stores import RedisCache, RedisCropStore
from coolhunter_api.infrastructure.refiner import NumpyRefiner
from coolhunter_api.infrastructure.serpapi import SerpApiSearch
from coolhunter_api.infrastructure.thumbnails import HttpThumbnailFetcher
from coolhunter_api.platform.settings import Settings

_SEARCH_TIMEOUT_SECONDS = 10.0
_REDIS_TIMEOUT_SECONDS = 2


def _http_client(timeout: float, closers: list[Any]) -> httpx.AsyncClient:
    client = httpx.AsyncClient(timeout=timeout, follow_redirects=False)
    closers.append(client.aclose)
    return client


def _redis(url: Any, closers: list[Any]) -> Redis:
    # No decode_responses: crops are bytes. The timeouts keep a down Redis from
    # hanging a request; the stores turn the resulting error into a miss.
    client = Redis.from_url(
        str(url),
        socket_timeout=_REDIS_TIMEOUT_SECONDS,
        socket_connect_timeout=_REDIS_TIMEOUT_SECONDS,
    )
    closers.append(client.aclose)
    return client


def _finder(settings: Settings) -> CoreGarmentFinder:
    version = f"{settings.segmenter_weights.name}+{settings.person_weights.name}"
    return CoreGarmentFinder(
        LazyYolo(settings.segmenter_weights),
        LazyYolo(settings.person_weights),
        version,
    )


def _describer(settings: Settings) -> LangChainDescriber:
    key = settings.vlm_api_key
    return LangChainDescriber(
        base_url=str(settings.vlm_base_url),
        model=settings.vlm_model,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.vlm_timeout_seconds,
    )


def _person_describer(settings: Settings) -> LangChainPersonDescriber:
    # The same endpoint and model as the garment describer; the entrypoint refuses to
    # start when it is enabled and the endpoint is not on this machine (ADR 0006).
    key = settings.vlm_api_key
    return LangChainPersonDescriber(
        base_url=str(settings.vlm_base_url),
        model=settings.vlm_model,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.vlm_timeout_seconds,
    )


def _chat_agent(settings: Settings) -> LangGraphChatAgent:
    # A loopback endpoint (Ollama) may run without a key; the entrypoint refuses to
    # start when chat is on with a remote endpoint and no key.
    key = settings.chat_api_key
    return LangGraphChatAgent(
        base_url=str(settings.chat_base_url),
        model=settings.chat_model,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.chat_timeout_seconds,
        max_tool_calls=settings.chat_max_tool_calls,
    )


def gateway_chats(settings: Settings) -> GatewayChats:
    """The shopper's chat models on AI Gateway, zero data retention on every request.

    Raises GatewayNotConfigured with neither AI_GATEWAY_API_KEY nor VERCEL_OIDC_TOKEN.
    """
    return GatewayChats.from_settings(settings)


def gateway_intent_reader(
    settings: Settings, chats: GatewayChats
) -> GatewayIntentReader:
    return GatewayIntentReader(chats=chats, timeout=settings.chat_timeout_seconds)


def gateway_facts_agent(settings: Settings, chats: GatewayChats) -> GatewayFactsAgent:
    return GatewayFactsAgent(chats=chats, timeout=settings.chat_timeout_seconds)


def _shopping_search(key: SecretStr | None, client: httpx.AsyncClient) -> SerpApiSearch:
    if key is None:
        raise RuntimeError("COOLHUNTER_SERPAPI_KEY is not set")
    return SerpApiSearch(key, client, timeout=_SEARCH_TIMEOUT_SECONDS)


def _embedder(name: str, revision: str) -> CoreEmbedder:
    def load() -> Any:
        from coolhunter_core import embedders

        # load_embedder falls back from mps to cpu on its own; `revision` pins
        # dinov2 and is ignored by the other embedders.
        return embedders.load_embedder(name, revision=revision)

    return CoreEmbedder(name, revision, load)


class AdaptersContainer(containers.DeclarativeContainer):
    settings = providers.Dependency(instance_of=Settings)

    # Async close callables of the resources this container actually built, in
    # build order. entrypoints.lifespan drains it, so shutdown never builds a
    # client just to close it (Singleton providers expose no "is built" check).
    closers = providers.Singleton(list)

    http_client = providers.Singleton(
        _http_client,
        timeout=settings.provided.thumbnail_timeout_seconds,
        closers=closers,
    )
    redis_client = providers.Singleton(
        _redis, url=settings.provided.redis_url, closers=closers
    )

    finder = providers.Singleton(_finder, settings=settings)
    describer = providers.Singleton(_describer, settings=settings)
    person_describer = providers.Singleton(_person_describer, settings=settings)
    person_cropper = providers.Singleton(PillowPersonCropper)
    chat_agent = providers.Singleton(_chat_agent, settings=settings)
    shopping_search = providers.Singleton(
        _shopping_search, key=settings.provided.serpapi_key, client=http_client
    )
    thumbnail_fetcher = providers.Singleton(
        HttpThumbnailFetcher,
        client=http_client,
        hosts=settings.provided.thumbnail_hosts,
        max_bytes=settings.provided.thumbnail_max_bytes,
        timeout=settings.provided.thumbnail_timeout_seconds,
    )
    keiki_client = providers.Singleton(
        KeikiClient, client=http_client, hosts=settings.provided.keiki_hosts
    )
    embedders = providers.List(
        providers.Singleton(_embedder, "dinov2", settings.provided.dinov2_revision),
        providers.Singleton(
            _embedder, "fashionclip", settings.provided.fashionclip_revision
        ),
    )
    refiner = providers.Singleton(NumpyRefiner)
    cache = providers.Singleton(RedisCache, client=redis_client)
    crop_store = providers.Singleton(RedisCropStore, client=redis_client)
    quota_store = providers.Singleton(
        SqliteQuotaStore, path=settings.provided.quota_db_path
    )
    conversation_store = providers.Singleton(
        SqliteConversationStore, path=settings.provided.conversation_db_path
    )
