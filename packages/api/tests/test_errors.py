import pytest
from coolhunter_api.platform import errors


@pytest.mark.parametrize(
    ("cls", "status", "slug"),
    [
        (errors.AppError, 500, "internal-error"),
        (errors.DomainRuleViolation, 422, "domain-rule-violation"),
        (errors.InvalidPhoto, 422, "invalid-photo"),
        (errors.PhotoTooLarge, 413, "photo-too-large"),
        (errors.CropExpired, 410, "crop-expired"),
        (errors.CropFragmentary, 422, "crop-fragmentary"),
        (errors.SearchCapExhausted, 503, "search-cap-exhausted"),
        (errors.UpstreamError, 502, "upstream-error"),
        (errors.DescriberFailed, 502, "describer-failed"),
        (errors.SearchFailed, 502, "search-failed"),
        (errors.ThumbnailRejected, 502, "thumbnail-rejected"),
        (errors.ChatFailed, 502, "chat-failed"),
        (errors.NoFaceFound, 422, "no-face-found"),
        (errors.TooDark, 422, "too-dark"),
        (errors.ConversationNotFound, 404, "conversation-not-found"),
        (errors.Unauthorized, 401, "unauthorized"),
    ],
)
def test_status_and_slug(cls, status, slug):
    error = cls("something went wrong")
    assert (error.status, error.slug) == (status, slug)
    assert error.detail == "something went wrong"
    assert str(error) == "something went wrong"


def test_subclass_relations():
    for cls in (
        errors.DescriberFailed,
        errors.SearchFailed,
        errors.ThumbnailRejected,
        errors.ChatFailed,
    ):
        assert issubclass(cls, errors.UpstreamError)
    for cls in (
        errors.DomainRuleViolation,
        errors.InvalidPhoto,
        errors.PhotoTooLarge,
        errors.CropExpired,
        errors.SearchCapExhausted,
        errors.UpstreamError,
        errors.NoFaceFound,
        errors.TooDark,
        errors.ConversationNotFound,
        errors.Unauthorized,
    ):
        assert issubclass(cls, errors.AppError)


def test_title():
    assert errors.CropExpired("gone").title == "Crop expired"
    assert errors.SearchCapExhausted("x").title == "Search cap exhausted"
    assert errors.AppError("x").title == "Internal error"
