"""The API's error hierarchy. Stdlib only: domain and application import this module."""


class AppError(Exception):
    """Base class for every error the API raises on purpose."""

    status = 500
    slug = "internal-error"

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail)
        self.detail = detail

    @property
    def title(self) -> str:
        return self.slug.replace("-", " ").capitalize()


class DomainRuleViolation(AppError):
    """A business rule was broken."""

    status = 422
    slug = "domain-rule-violation"


class InvalidPhoto(AppError):
    """The upload is not a usable photo."""

    status = 422
    slug = "invalid-photo"


class InvalidStyleQuiz(AppError):
    """The style quiz answers do not fit the quiz."""

    status = 422
    slug = "invalid-style-quiz"


class InvalidFragranceQuiz(AppError):
    status = 422
    slug = "invalid-fragrance-quiz"


class StudyNotReady(AppError):
    """The colour study is not at the step this action needs."""

    status = 409
    slug = "study-not-ready"


class PhotoTooLarge(AppError):
    """The upload exceeds the size limits."""

    status = 413
    slug = "photo-too-large"


class CropExpired(AppError):
    """The crop is no longer held."""

    status = 410
    slug = "crop-expired"


class CropFragmentary(AppError):
    """The crop shows too little of the garment to describe reliably."""

    status = 422
    slug = "crop-fragmentary"


class SearchCapExhausted(AppError):
    """No search can run within the monthly cap."""

    status = 503
    slug = "search-cap-exhausted"


class CatalogBusy(AppError):
    """The product catalog is rate limiting us or ran out of time."""

    status = 503
    slug = "catalog-busy"


class UpstreamError(AppError):
    """An outside service failed."""

    status = 502
    slug = "upstream-error"


class FragranceCatalogUnavailable(UpstreamError):
    """The olfactory profile catalog failed to answer."""

    slug = "fragrance-catalog-unavailable"


class FragranceQueryRejected(AppError):
    """A fragrance request exceeds what the provider accepts; it was not sent."""

    status = 422
    slug = "fragrance-query-rejected"


class FragranceNotInIndex(AppError):
    """The fragrance index does not cover this fragrance or house."""

    status = 404
    slug = "fragrance-not-in-index"


class DescriberFailed(UpstreamError):
    """The description service failed."""

    slug = "describer-failed"


class SearchFailed(UpstreamError):
    """The search service failed."""

    slug = "search-failed"


class ThumbnailRejected(UpstreamError):
    """A listing thumbnail was refused (host, size or content)."""

    slug = "thumbnail-rejected"


class ChatFailed(UpstreamError):
    """The chat model failed or ran out of time."""

    slug = "chat-failed"


class NoFaceFound(AppError):
    """The selfie shows no face the colour study can measure."""

    status = 422
    slug = "no-face-found"


class TooDark(AppError):
    """The selfie is too dark to read colours from."""

    status = 422
    slug = "too-dark"


class ConversationNotFound(AppError):
    """The conversation does not exist, or belongs to another user."""

    status = 404
    slug = "conversation-not-found"


class SearchNotFound(AppError):
    """No catalog search of this conversation has the reference given."""

    status = 404
    slug = "search-not-found"


class StalePage(AppError):
    """The provider no longer takes the search's cursor: start again from the first
    batch the conversation holds, never read the provider's first page as the next."""

    status = 409
    slug = "stale-page"


class Unauthorized(AppError):
    """The request carries no valid session token."""

    status = 401
    slug = "unauthorized"


class ScentsConflict(AppError):
    """Stated scents cannot be kept while the fragrance quiz is saved."""

    status = 409
    slug = "scents-conflict"


class InvalidProfileChange(AppError):
    """A requested profile change names a country, currency or size that is not valid."""

    status = 422
    slug = "invalid-profile"


class InvalidGarmentChange(AppError):
    """A requested garment change names a type or colour that is not on the list."""

    status = 422
    slug = "invalid-garment-change"


class GarmentNotFound(AppError):
    """The garment does not exist, or belongs to another user."""

    status = 404
    slug = "garment-not-found"


class DailyLimitReached(AppError):
    """Today's photo allowance is used up."""

    status = 409
    slug = "daily-limit-reached"


class ClosetFull(AppError):
    """The closet holds as many garments as it can."""

    status = 409
    slug = "closet-full"


class PhotoMissing(AppError):
    """The closet picture is not in storage."""

    status = 404
    slug = "photo-missing"
