from dependency_injector import containers, providers

from coolhunter_api.platform.clock import SystemClock
from coolhunter_api.platform.settings import Settings


class PlatformContainer(containers.DeclarativeContainer):
    settings = providers.Singleton(Settings)
    clock = providers.Singleton(SystemClock)
