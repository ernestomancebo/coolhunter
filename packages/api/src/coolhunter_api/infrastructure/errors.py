"""Translation of third-party failures into the API's own errors."""

from coolhunter_api.platform.errors import UpstreamError


def to_upstream[E: UpstreamError](error: Exception, cls: type[E]) -> E:
    """An empty-detail `cls`; nothing of `error` (a URL, a key, a response body) reaches the message.

    Raise it with `raise to_upstream(error, cls) from None` so the cause is not chained either.
    """
    del error
    return cls("")
