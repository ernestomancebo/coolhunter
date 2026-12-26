"""Composition roots: wire the use cases to their ports and settings.

ApplicationContainer serves the photo-matching app (entrypoints.main);
ShopperContainer serves the slim shopper app (entrypoints.shopper_main) and
reaches none of the matching pipeline's adapters.
"""

from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any

from dependency_injector import containers, providers
from redis.asyncio import Redis

from coolhunter_api.application.catalog_cache import CachedCatalog
from coolhunter_api.application.closet import Closet, ClosetSweep
from coolhunter_api.application.closet_intake import ClosetIntake
from coolhunter_api.application.closet_reading import ReadGarment
from coolhunter_api.application.colour_study import ColourStudyFlow
from coolhunter_api.application.colour_study_actions import ColourStudyActions
from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.describe_people import DescribePeople
from coolhunter_api.application.facts import FactsTurn
from coolhunter_api.application.find_garments import FindGarments
from coolhunter_api.application.find_products import FindProducts
from coolhunter_api.application.forget_me import ForgetMe
from coolhunter_api.application.fragrance_advisor import FragranceAdvisor
from coolhunter_api.application.fragrance_details import FragranceDetailService
from coolhunter_api.application.fragrance_discovery import FragranceDiscovery
from coolhunter_api.application.fragrance_quiz import FragranceQuiz
from coolhunter_api.application.match_outfit import MatchOutfit
from coolhunter_api.application.phrasebook import Phrasebook
from coolhunter_api.application.ports import (
    CatalogSearch,
    Clock,
    Describer,
    Embedder,
    GarmentFinder,
    ShoppingSearch,
)
from coolhunter_api.application.ports import (
    FragranceDiscovery as FragranceDiscoveryPort,
)
from coolhunter_api.application.product_search_pages import ProductSearchPages
from coolhunter_api.application.profile_settings import ProfileSettings
from coolhunter_api.application.purge import DeleteConversation, PurgeExpired
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.application.style_quiz import StyleQuiz
from coolhunter_api.domain.match import Versions
from coolhunter_api.infrastructure.agent_memory import AgentMemory
from coolhunter_api.infrastructure.container import (
    AdaptersContainer,
    ShopperAdaptersContainer,
)
from coolhunter_api.infrastructure.redis_catalog_cache import RedisCatalogCache
from coolhunter_api.infrastructure.shopper_agent import LangGraphShopperAgent
from coolhunter_api.platform.container import PlatformContainer
from coolhunter_api.platform.settings import Settings


def _versions(
    finder: GarmentFinder,
    describer: Describer,
    shopping_search: ShoppingSearch,
    embedders: Sequence[Embedder],
) -> Versions:
    return Versions(
        segmenter=finder.version,
        embedders=tuple((e.name, e.revision) for e in embedders),
        vlm_model=describer.model_id,
        search_engine=shopping_search.engine,
    )


def _when_enabled(enabled: bool, use_case: DescribePeople) -> DescribePeople | None:
    return use_case if enabled else None


def _cached_catalog(
    inner: CatalogSearch, clock: Clock, redis: Redis | None
) -> CatalogSearch:
    # the shared Redis when configured, so every container sees one cache
    if redis is not None:
        return RedisCatalogCache(inner, redis)
    return CachedCatalog(inner, clock)


class ApplicationContainer(containers.DeclarativeContainer):
    platform = providers.Container(PlatformContainer)
    adapters = providers.Container(AdaptersContainer, settings=platform.settings)

    _settings = platform.settings.provided

    versions = providers.Callable(
        _versions,
        finder=adapters.finder,
        describer=adapters.describer,
        shopping_search=adapters.shopping_search,
        embedders=adapters.embedders,
    )

    find_garments = providers.Factory(
        FindGarments,
        finder=adapters.finder,
        crops=adapters.crop_store,
        crop_ttl_seconds=_settings.crop_ttl_seconds,
    )
    describe_garment = providers.Factory(
        DescribeGarment,
        describer=adapters.describer,
        cache=adapters.cache,
        crops=adapters.crop_store,
        max_chars=_settings.description_max_chars,
        ttl_seconds=_settings.cache_ttl_seconds,
        use_class_hint=_settings.describe_with_class_hint,
        model_id=adapters.describer.provided.model_id,
    )
    describe_people = providers.Factory(
        DescribePeople,
        describer=adapters.person_describer,
        cropper=adapters.person_cropper,
        cache=adapters.cache,
        max_chars=_settings.description_max_chars,
        ttl_seconds=_settings.cache_ttl_seconds,
        model_id=adapters.person_describer.provided.model_id,
    )
    search_listings = providers.Factory(
        SearchListings,
        search=adapters.shopping_search,
        cache=adapters.cache,
        gl=_settings.search_gl,
        hl=_settings.search_hl,
        ttl_seconds=_settings.cache_ttl_seconds,
        quota=adapters.quota_store,
        clock=platform.clock,
        monthly_cap=_settings.monthly_search_cap,
    )
    refine_listings = providers.Factory(
        RefineListings,
        fetcher=adapters.thumbnail_fetcher,
        embedders=adapters.embedders,
        refiner=adapters.refiner,
        cache=adapters.cache,
        crops=adapters.crop_store,
        top_n=_settings.refine_top_n,
        ttl_seconds=_settings.cache_ttl_seconds,
        fetch_deadline_seconds=_settings.refine_fetch_deadline_seconds,
    )
    search_budget = providers.Factory(
        SearchBudget,
        search=search_listings,
        quota=adapters.quota_store,
        clock=platform.clock,
        monthly_cap=_settings.monthly_search_cap,
    )
    match_outfit = providers.Factory(
        MatchOutfit,
        find=find_garments,
        describe=describe_garment,
        search=search_listings,
        refine=refine_listings,
        budget=search_budget,
        max_garments=_settings.max_garments_per_photo,
        max_concurrency=_settings.max_concurrency,
        versions=versions,
        describe_people=providers.Callable(
            _when_enabled, _settings.person_describer_enabled, describe_people
        ),
    )


def _fragrance_advisor(
    settings: Settings,
    discovery: Callable[[], FragranceDiscoveryPort],
    clock: Clock,
) -> FragranceAdvisor | None:
    """The shopper's fragrance advisor; None, and no 10ML client, while its flag is off."""
    if not settings.fragrance_tools_enabled:
        return None
    return FragranceAdvisor(discovery(), clock)


def _fragrance_details(
    settings: Settings, discovery: Callable[[], FragranceDiscoveryPort]
) -> FragranceDetailService | None:
    """The panel's detail service; None, and no 10ML client, while the flag is off."""
    if not settings.fragrance_tools_enabled:
        return None
    return FragranceDetailService(discovery())


def _shopper_agent(
    settings: Settings,
    memory: AgentMemory | None,
    chats: Any,
    profiles: Any,
    hunts: Any,
    clock: Clock,
    find_products: FindProducts,
    study: ColourStudyFlow,
    fragrance: FragranceAdvisor | None = None,
) -> LangGraphShopperAgent | None:
    if memory is None:
        return None
    return LangGraphShopperAgent(
        chat=chats,
        profiles=profiles,
        hunts=hunts,
        clock=clock,
        checkpointer=memory.checkpointer,
        find_products=find_products if settings.catalog_enabled else None,
        study_begin=study.begin,
        window_tokens=settings.agent_window_tokens,
        max_tool_calls=settings.agent_max_tool_calls,
        pending_retention=timedelta(days=settings.conversation_retention_days),
        threads=memory.thread_ids,
        fragrance=fragrance,
    )


class ShopperContainer(containers.DeclarativeContainer):
    platform = providers.Container(PlatformContainer)
    adapters = providers.Container(ShopperAdaptersContainer, settings=platform.settings)

    # the reviewed phrasings of the fixed lines, read once
    phrases = providers.Singleton(Phrasebook.load)
    facts = providers.Singleton(
        FactsTurn,
        profiles=adapters.profiles,
        agent=adapters.stylist,
        clock=platform.clock,
        phrases=phrases,
    )
    study = providers.Singleton(
        ColourStudyFlow,
        studies=adapters.studies,
        profiles=adapters.profiles,
        inbox=adapters.selfie_inbox,
        analyser=adapters.face_analyser,
        clock=platform.clock,
        classifier=adapters.intent_classifier,
        phrases=phrases,
    )
    study_actions = providers.Singleton(
        ColourStudyActions,
        studies=adapters.studies,
        profiles=adapters.profiles,
        inbox=adapters.selfie_inbox,
        analyser=adapters.face_analyser,
        clock=platform.clock,
    )
    # the one catalog cache: the finder's searches warm it, the cards read it
    cached_catalog = providers.Singleton(
        _cached_catalog,
        inner=adapters.catalog,
        clock=platform.clock,
        redis=adapters.catalog_redis,
    )
    find_products = providers.Singleton(FindProducts, catalog=cached_catalog)
    # a recorded search's further batches: no model, no new message
    product_search_pages = providers.Singleton(
        ProductSearchPages,
        conversations=adapters.conversations,
        find=find_products,
    )
    # the shopper's fragrance tools (COOLHUNTER_FRAGRANCE_TOOLS_ENABLED); the 10ML
    # client is made only when the flag is on
    fragrance_advisor = providers.Singleton(
        _fragrance_advisor,
        settings=platform.settings,
        discovery=adapters.fragrance_discovery.provider,
        clock=platform.clock,
    )
    # the results panel's notes and links, from the same flag and the same client
    fragrance_details = providers.Singleton(
        _fragrance_details,
        settings=platform.settings,
        discovery=adapters.fragrance_discovery.provider,
    )
    # the model-led shopper (COOLHUNTER_AGENT_ENABLED); None runs the routed graph
    shopper_agent = providers.Singleton(
        _shopper_agent,
        settings=platform.settings,
        memory=adapters.agent_memory,
        chats=adapters.gateway_chats,
        profiles=adapters.profiles,
        hunts=adapters.hunts,
        clock=platform.clock,
        find_products=find_products,
        study=study,
        fragrance=fragrance_advisor,
    )
    forget_me = providers.Singleton(
        ForgetMe,
        profiles=adapters.profiles,
        conversations=adapters.conversations,
        studies=adapters.studies,
        blobs=adapters.conversation_blobs,
        inbox=adapters.selfie_inbox,
        hunts=adapters.hunts,
        working=adapters.agent_memory,
        closet=adapters.closet,
        closet_files=adapters.closet_files,
    )
    profile_settings = providers.Singleton(
        ProfileSettings,
        profiles=adapters.profiles,
        clock=platform.clock,
    )
    style_quiz = providers.Singleton(
        StyleQuiz,
        profiles=adapters.profiles,
        clock=platform.clock,
    )
    fragrance_discovery = providers.Singleton(
        FragranceDiscovery, catalog=adapters.fragrance_catalog
    )
    fragrance_quiz = providers.Singleton(
        FragranceQuiz,
        profiles=adapters.profiles,
        clock=platform.clock,
        discovery=fragrance_discovery,
    )
    closet = providers.Singleton(
        Closet,
        store=adapters.closet,
        files=adapters.closet_files,
        profiles=adapters.profiles,
        clock=platform.clock,
    )
    closet_intake = providers.Singleton(
        ClosetIntake,
        store=adapters.closet,
        files=adapters.closet_files,
        clock=platform.clock,
    )
    read_garment = providers.Singleton(
        ReadGarment,
        store=adapters.closet,
        files=adapters.closet_files,
        cutter=adapters.garment_cutter,
        reader=adapters.garment_reader,
        clock=platform.clock,
        at_once=platform.settings.provided.closet_reads_at_once,
    )
    delete_conversation = providers.Singleton(
        DeleteConversation,
        conversations=adapters.conversations,
        blobs=adapters.conversation_blobs,
    )
    closet_sweep = providers.Singleton(
        ClosetSweep, store=adapters.closet, files=adapters.closet_files
    )
    purge = providers.Singleton(
        PurgeExpired,
        conversations=adapters.conversations,
        blobs=adapters.conversation_blobs,
        studies=adapters.studies,
        inbox=adapters.selfie_inbox,
        clock=platform.clock,
        retention=providers.Callable(
            timedelta, days=platform.settings.provided.conversation_retention_days
        ),
        pending=shopper_agent,
        closet=closet_sweep,
    )
