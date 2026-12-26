"""Adapter providers. The real adapters are the defaults; tests override any slot with a fake.

Resolving a provider never loads a model or touches the network: the YOLO weights and the
embedders load on first use (startup does not warm them), and the Redis and httpx
clients connect lazily. The same holds for the shopper's adapters: the Postgres engine
connects on first use, Clerk's JWKS is fetched on the first token, and the MediaPipe
models and the cutout model load on the first photo.

AdaptersContainer serves the photo-matching app; ShopperAdaptersContainer serves the
slim shopper app and holds nothing of the matching pipeline (no Redis, SerpAPI, YOLO,
embedders, quota or Keiki).
"""

from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from dependency_injector import containers, providers
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from coolhunter_api.infrastructure.agent_memory import AgentMemory, build_agent_memory
from coolhunter_api.infrastructure.blob_inbox import BlobSelfieInbox
from coolhunter_api.infrastructure.blob_store import (
    BlobConnection,
    BlobConversationBlobs,
)
from coolhunter_api.infrastructure.clerk_auth import ClerkVerifier
from coolhunter_api.infrastructure.closet_files import BlobClosetFiles
from coolhunter_api.infrastructure.closet_store import SqlClosetStore
from coolhunter_api.infrastructure.conversation_store import SqliteConversationStore
from coolhunter_api.infrastructure.garment_cutout import (
    LazyU2Netp,
    OnnxGarmentCutter,
)
from coolhunter_api.infrastructure.garment_reader import GatewayGarmentReader
from coolhunter_api.infrastructure.gateway_decisions import GatewayIntentClassifier
from coolhunter_api.infrastructure.gateway_intent import GatewayIntentReader
from coolhunter_api.infrastructure.gateway_llm import GatewayChats
from coolhunter_api.infrastructure.keiki import KeikiClient
from coolhunter_api.infrastructure.lazy_yolo import LazyYolo
from coolhunter_api.infrastructure.mediapipe_face import (
    LazyLandmarker,
    LazySegmenter,
    MediaPipeFaceAnalyser,
)
from coolhunter_api.infrastructure.pg_stores import (
    SqlColourStudyStore,
    SqlConversationHistory,
    SqlProfileStore,
    create_engine,
)
from coolhunter_api.infrastructure.photo_limit import PhotoLimit
from coolhunter_api.infrastructure.quota import SqliteQuotaStore
from coolhunter_api.infrastructure.redis_stores import RedisCache, RedisCropStore
from coolhunter_api.infrastructure.serpapi import SerpApiSearch
from coolhunter_api.infrastructure.shopify_catalog import ShopifyCatalog, ShopifyToken
from coolhunter_api.infrastructure.store_stores import (
    StoreColourStudyStore,
    StoreHuntStore,
    StoreProfileStore,
)
from coolhunter_api.infrastructure.stylist import GatewayStylist
from coolhunter_api.infrastructure.tenml_catalog import TenMLCatalog
from coolhunter_api.infrastructure.tenml_mcp import TenMLDiscovery
from coolhunter_api.infrastructure.thumbnails import HttpThumbnailFetcher
from coolhunter_api.infrastructure.vercel_oidc import oidc_token_source
from coolhunter_api.platform.clock import SystemClock
from coolhunter_api.platform.settings import Settings

if TYPE_CHECKING:
    from coolhunter_api.infrastructure.chat_agent import LangGraphChatAgent
    from coolhunter_api.infrastructure.core_finder import CoreGarmentFinder
    from coolhunter_api.infrastructure.describer import LangChainDescriber
    from coolhunter_api.infrastructure.embedders import CoreEmbedder
    from coolhunter_api.infrastructure.person_describer import (
        LangChainPersonDescriber,
    )

_SEARCH_TIMEOUT_SECONDS = 10.0
_REDIS_TIMEOUT_SECONDS = 2
_CATALOG_TIMEOUT_SECONDS = 8.0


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
    from coolhunter_api.infrastructure.core_finder import CoreGarmentFinder

    version = f"{settings.segmenter_weights.name}+{settings.person_weights.name}"
    return CoreGarmentFinder(
        LazyYolo(settings.segmenter_weights),
        LazyYolo(settings.person_weights),
        version,
    )


def _describer(settings: Settings) -> LangChainDescriber:
    from coolhunter_api.infrastructure.describer import LangChainDescriber

    key = settings.vlm_api_key
    return LangChainDescriber(
        base_url=str(settings.vlm_base_url),
        model=settings.vlm_model,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.vlm_timeout_seconds,
    )


def _person_describer(settings: Settings) -> LangChainPersonDescriber:
    from coolhunter_api.infrastructure.person_describer import (
        LangChainPersonDescriber,
    )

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
    from coolhunter_api.infrastructure.chat_agent import LangGraphChatAgent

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


def gateway_stylist(settings: Settings, chats: GatewayChats) -> GatewayStylist:
    return GatewayStylist(chats=chats, timeout=settings.chat_timeout_seconds)


def _shopping_search(key: SecretStr | None, client: httpx.AsyncClient) -> SerpApiSearch:
    if key is None:
        raise RuntimeError("COOLHUNTER_SERPAPI_KEY is not set")
    return SerpApiSearch(key, client, timeout=_SEARCH_TIMEOUT_SECONDS)


# Plain functions with a local import, not dotted-string providers: dependency_injector
# resolves a string with inspect.stack(), which reads source for every frame (0.3 s).
def _person_cropper() -> Any:
    from coolhunter_api.infrastructure.person_crop import PillowPersonCropper

    return PillowPersonCropper()


def _refiner() -> Any:
    from coolhunter_api.infrastructure.refiner import NumpyRefiner

    return NumpyRefiner()


def _embedder(name: str, revision: str) -> CoreEmbedder:
    from coolhunter_api.infrastructure.embedders import CoreEmbedder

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
    person_cropper = providers.Singleton(_person_cropper)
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
    refiner = providers.Singleton(_refiner)
    cache = providers.Singleton(RedisCache, client=redis_client)
    crop_store = providers.Singleton(RedisCropStore, client=redis_client)
    quota_store = providers.Singleton(
        SqliteQuotaStore, path=settings.provided.quota_db_path
    )
    conversation_store = providers.Singleton(
        SqliteConversationStore, path=settings.provided.conversation_db_path
    )


# --- the shopper


def _engine(url: SecretStr | None, closers: list[Any]) -> AsyncEngine:
    if url is None:
        raise RuntimeError("COOLHUNTER_DATABASE_URL (or DATABASE_URL) is not set")
    engine = create_engine(url.get_secret_value())
    closers.append(engine.dispose)
    return engine


def _clerk_verifier(settings: Settings, closers: list[Any]) -> ClerkVerifier:
    """Raises ClerkNotConfigured, naming the settings, when no issuer or no
    authorized party is known."""
    client = httpx.Client()

    async def close() -> None:
        client.close()

    verifier = ClerkVerifier.from_settings(settings, http_client=client)
    closers.append(close)
    return verifier


def _shopper_chats(settings: Settings) -> GatewayChats:
    # An explicit token source: the OIDC token arrives with each request, so
    # startup must not require VERCEL_OIDC_TOKEN.
    return GatewayChats.from_settings(settings, token_source=oidc_token_source())


def _garment_reader(settings: Settings) -> GatewayGarmentReader:
    # Its own chats: one model, no fallback; the OIDC token arrives per request.
    key = settings.gateway_api_key
    chats = GatewayChats(
        base_url=str(settings.gateway_base_url),
        model=settings.closet_reader_model,
        api_key=key.get_secret_value() if key else None,
        timeout=settings.closet_reader_timeout_seconds,
        token_source=oidc_token_source(),
    )
    return GatewayGarmentReader(chats, settings.closet_reader_timeout_seconds)


def _intent_classifier(
    settings: Settings, closers: list[Any]
) -> GatewayIntentClassifier:
    client = httpx.AsyncClient()
    closers.append(client.aclose)
    return GatewayIntentClassifier.from_settings(
        settings, token_source=oidc_token_source(), http=client
    )


def _garment_cutter(
    segment: LazySegmenter,
    landmark: LazyLandmarker,
    weights: Path,
    threads: int,
    max_pixels: int,
    limit: PhotoLimit,
) -> OnnxGarmentCutter:
    mask = LazyU2Netp(weights, threads)
    return OnnxGarmentCutter(segment, landmark, mask, max_pixels, limit)


def _catalog(settings: Settings, closers: list[Any]) -> ShopifyCatalog:
    # One client for the catalog and its token; with no key, no token is sent.
    # An empty value (as .env.example leaves them) counts as no key.
    client = _http_client(_CATALOG_TIMEOUT_SECONDS, closers)
    key, secret = settings.shopify_api_key, settings.shopify_client_secret
    key_value = key.get_secret_value() if key is not None else ""
    secret_value = secret.get_secret_value() if secret is not None else ""
    token = (
        ShopifyToken(client, key_value, secret_value, SystemClock())
        if key_value and secret_value
        else None
    )
    return ShopifyCatalog(
        client,
        str(settings.shopify_catalog_url),
        str(settings.shopify_agent_profile_url),
        token,
        timeout=_CATALOG_TIMEOUT_SECONDS,
    )


def _fragrance_catalog(settings: Settings, closers: list[Any]) -> TenMLCatalog:
    return TenMLCatalog(
        _http_client(_CATALOG_TIMEOUT_SECONDS, closers),
        str(settings.tenml_api_url),
    )


def _fragrance_discovery(settings: Settings, closers: list[Any]) -> TenMLDiscovery:
    return TenMLDiscovery(
        _http_client(_CATALOG_TIMEOUT_SECONDS, closers),
        str(settings.tenml_mcp_url),
    )


def _catalog_redis(settings: Settings, closers: list[Any]) -> Redis | None:
    # The shared catalog cache is optional: no URL leaves the in-process cache.
    url = settings.cache_redis_url
    return _redis(url.get_secret_value(), closers) if url is not None else None


def _agent_memory(settings: Settings, closers: list[Any]) -> AgentMemory | None:
    """The model-led shopper's checkpointer and store; None while the flag is off.

    Built here, opened by the app's lifespan (`await memory.open()`).
    """
    if not settings.agent_enabled:
        return None
    url = settings.database_url
    if url is None:
        raise RuntimeError("COOLHUNTER_DATABASE_URL (or DATABASE_URL) is not set")
    memory = build_agent_memory(url.get_secret_value())
    closers.append(memory.close)
    return memory


def _profile_store(engine: AsyncEngine, memory: AgentMemory | None) -> Any:
    return (
        SqlProfileStore(engine)
        if memory is None
        else StoreProfileStore(memory.store, engine)
    )


def _study_store(engine: AsyncEngine, memory: AgentMemory | None) -> Any:
    return (
        SqlColourStudyStore(engine)
        if memory is None
        else StoreColourStudyStore(memory.store)
    )


def _hunt_store(memory: AgentMemory | None) -> StoreHuntStore | None:
    return None if memory is None else StoreHuntStore(memory.store)


class ShopperAdaptersContainer(containers.DeclarativeContainer):
    settings = providers.Dependency(instance_of=Settings)

    # Async close callables of what was built, drained on shutdown (see lifespan).
    closers = providers.Singleton(list)

    engine = providers.Singleton(
        _engine, url=settings.provided.database_url, closers=closers
    )
    agent_memory = providers.Singleton(
        _agent_memory, settings=settings, closers=closers
    )
    profiles = providers.Singleton(_profile_store, engine=engine, memory=agent_memory)
    hunts = providers.Singleton(_hunt_store, memory=agent_memory)
    conversations = providers.Singleton(SqlConversationHistory, engine=engine)
    studies = providers.Singleton(_study_store, engine=engine, memory=agent_memory)
    closet = providers.Singleton(SqlClosetStore, engine=engine)

    blob_connection = providers.Singleton(BlobConnection.from_settings, settings)
    selfie_inbox = providers.Singleton(
        BlobSelfieInbox,
        connection=blob_connection,
        max_bytes=settings.provided.upload_max_bytes,
    )
    conversation_blobs = providers.Singleton(
        BlobConversationBlobs, connection=blob_connection
    )

    closet_files = providers.Singleton(
        BlobClosetFiles,
        connection=blob_connection,
        max_bytes=settings.provided.upload_max_bytes,
    )

    clerk_verifier = providers.Singleton(
        _clerk_verifier, settings=settings, closers=closers
    )
    gateway_chats = providers.Singleton(_shopper_chats, settings=settings)
    intent_reader = providers.Singleton(
        gateway_intent_reader, settings=settings, chats=gateway_chats
    )
    intent_classifier = providers.Singleton(
        _intent_classifier, settings=settings, closers=closers
    )
    stylist = providers.Singleton(
        gateway_stylist, settings=settings, chats=gateway_chats
    )
    # one of each per container: the face analyser and the person check share them
    segmenter = providers.Singleton(
        LazySegmenter, settings.provided.selfie_segmenter_weights
    )
    landmarker = providers.Singleton(
        LazyLandmarker, settings.provided.face_landmarker_weights
    )
    # selfie analyses and garment cuts take turns: one heavy photo at a time
    photo_limit = providers.Singleton(PhotoLimit)
    face_analyser = providers.Singleton(
        MediaPipeFaceAnalyser,
        segment=segmenter,
        landmark=landmarker,
        max_pixels=settings.provided.upload_max_pixels,
        limit=photo_limit,
    )
    garment_cutter = providers.Singleton(
        _garment_cutter,
        segment=segmenter,
        landmark=landmarker,
        weights=settings.provided.garment_cutout_weights,
        threads=settings.provided.garment_cutout_threads,
        max_pixels=settings.provided.upload_max_pixels,
        limit=photo_limit,
    )
    garment_reader = providers.Singleton(_garment_reader, settings=settings)
    catalog = providers.Singleton(_catalog, settings=settings, closers=closers)
    fragrance_catalog = providers.Singleton(
        _fragrance_catalog, settings=settings, closers=closers
    )
    fragrance_discovery = providers.Singleton(
        _fragrance_discovery, settings=settings, closers=closers
    )
    catalog_redis = providers.Singleton(
        _catalog_redis, settings=settings, closers=closers
    )
