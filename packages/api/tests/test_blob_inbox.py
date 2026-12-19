import asyncio
from datetime import timedelta

import httpx
import pytest
from coolhunter_api.application.ports import SelfieInbox
from coolhunter_api.infrastructure.blob_inbox import SELFIE_MAX_AGE, BlobSelfieInbox
from coolhunter_api.infrastructure.blob_store import BlobConnection
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge, UpstreamError
from coolhunter_api.testing import OWNER

OIDC_TOKEN = "oidc.header.payload"
SELFIE = f"selfies/{OWNER}/0b6f7c1e-3a8e-4bb5-9a43-4f0cbb7d1f52"
MAX_BYTES = 10_000


def inbox(server, max_bytes: int = MAX_BYTES) -> BlobSelfieInbox:
    return BlobSelfieInbox(
        BlobConnection(
            store_id=server.store_id,
            token_source=lambda: OIDC_TOKEN,
            client_factory=server.client,
        ),
        max_bytes=max_bytes,
    )


def take(server, pathname: str = SELFIE, owner: str = OWNER, **kwargs) -> bytes:
    return asyncio.run(inbox(server, **kwargs).take(pathname, owner))


def test_it_is_a_selfie_inbox_port(blob_server):
    assert isinstance(inbox(blob_server), SelfieInbox)


def test_take_returns_the_selfie_and_deletes_it(blob_server):
    content = bytes(range(256)) * 20
    blob_server.put(SELFIE, content)

    assert take(blob_server) == content
    assert blob_server.deleted == [SELFIE]
    assert blob_server.blobs == {}


def test_the_download_is_private_and_authenticated(blob_server):
    blob_server.put(SELFIE, b"jpeg")

    take(blob_server)

    download = blob_server.requests[0]
    assert download.url.host.endswith(".private.blob.vercel-storage.com")
    assert download.headers["authorization"] == f"Bearer {OIDC_TOKEN}"


@pytest.mark.parametrize(
    "pathname",
    [
        f"selfies/user_someoneelse/{SELFIE.rsplit('/', 1)[1]}",
        f"selfies/{OWNER}/nested/name",
        f"selfies/{OWNER}/",
        f"conversations/{OWNER}/c1/crop.png",
        SELFIE.removeprefix("selfies/"),
    ],
)
def test_a_path_outside_the_owners_selfies_is_refused_and_nothing_deleted(
    blob_server, pathname
):
    blob_server.put(pathname, b"jpeg")

    with pytest.raises(InvalidPhoto):
        take(blob_server, pathname)

    assert blob_server.requests == []
    assert pathname in blob_server.blobs


def test_a_selfie_at_the_cap_is_taken(blob_server):
    blob_server.put(SELFIE, b"x" * MAX_BYTES)

    assert len(take(blob_server)) == MAX_BYTES


@pytest.mark.parametrize("content_length", [True, False])
def test_an_oversize_selfie_is_refused_unread_and_still_deleted(
    blob_server, content_length
):
    blob_server.content_length = content_length
    blob_server.put(SELFIE, b"x" * (MAX_BYTES * 50))

    with pytest.raises(PhotoTooLarge):
        take(blob_server)

    assert blob_server.deleted == [SELFIE]
    # never more than the cap plus one SDK chunk (64 KiB) is pulled off the wire
    assert blob_server.chunks_served <= (MAX_BYTES + 64 * 1024) // 1024 + 1


def test_a_missing_selfie_is_an_invalid_photo_and_its_delete_is_still_sent(
    blob_server,
):
    with pytest.raises(InvalidPhoto):
        take(blob_server)

    assert blob_server.deleted == [SELFIE]


def test_an_empty_selfie_is_an_invalid_photo_and_deleted(blob_server):
    blob_server.put(SELFIE, b"")

    with pytest.raises(InvalidPhoto):
        take(blob_server)

    assert blob_server.blobs == {}


@pytest.mark.parametrize(
    "error",
    [
        500,
        403,
        httpx.ConnectError(f"cannot reach https://x.blob.vercel-storage.com/{SELFIE}"),
    ],
)
def test_a_failed_download_is_an_upstream_error_and_the_selfie_is_deleted(
    blob_server, error
):
    blob_server.put(SELFIE, b"jpeg")
    blob_server.download_error = error

    with pytest.raises(UpstreamError) as raised:
        take(blob_server)

    assert blob_server.blobs == {}
    _assert_leaks_nothing(raised.value, blob_server)


def test_a_read_error_mid_download_still_deletes(blob_server):
    blob_server.put(SELFIE, b"x" * 5000)
    blob_server.stream_error = httpx.ReadError("connection reset")

    with pytest.raises(UpstreamError) as raised:
        take(blob_server)

    assert blob_server.blobs == {}
    _assert_leaks_nothing(raised.value, blob_server)


def test_a_failed_delete_after_a_good_read_is_an_upstream_error(blob_server):
    blob_server.put(SELFIE, b"jpeg")
    blob_server.delete_error = 503

    with pytest.raises(UpstreamError) as raised:
        take(blob_server)

    _assert_leaks_nothing(raised.value, blob_server)


def test_the_default_cap_is_the_upload_cap(clean_env, blob_server):
    from coolhunter_api.platform.settings import Settings

    clean_env.setenv("COOLHUNTER_UPLOAD_MAX_BYTES", "2048")
    clean_env.setenv("COOLHUNTER_BLOB_STORE_ID", blob_server.store_id)
    settings = Settings(_env_file=None)
    selfies = BlobSelfieInbox.from_settings(
        settings, token_source=lambda: OIDC_TOKEN, client_factory=blob_server.client
    )
    blob_server.put(SELFIE, b"x" * 2049)

    with pytest.raises(PhotoTooLarge):
        asyncio.run(selfies.take(SELFIE, OWNER))


def test_the_sweep_deletes_only_selfies_older_than_a_day(blob_server):
    now = blob_server.now
    blob_server.page_limit = 2
    old = [f"selfies/{OWNER}/old-{n}" for n in range(3)]
    for name in old:
        blob_server.put(name, uploaded_at=now - timedelta(days=1, seconds=1))
    blob_server.put(f"selfies/{OWNER}/fresh", uploaded_at=now - timedelta(hours=23))
    blob_server.put(f"selfies/{OWNER}/edge", uploaded_at=now - timedelta(days=1))
    blob_server.put(
        f"conversations/{'a' * 64}/c1/crop.png", uploaded_at=now - timedelta(days=9)
    )

    swept = asyncio.run(inbox(blob_server).sweep(now))

    assert swept == 3
    assert sorted(blob_server.deleted) == sorted(old)
    assert sorted(blob_server.blobs) == [
        f"conversations/{'a' * 64}/c1/crop.png",
        f"selfies/{OWNER}/edge",
        f"selfies/{OWNER}/fresh",
    ]


def test_a_sweep_with_nothing_to_do_sends_no_delete(blob_server):
    blob_server.put(f"selfies/{OWNER}/fresh")

    assert asyncio.run(inbox(blob_server).sweep(blob_server.now)) == 0
    assert blob_server.delete_batches == []


def test_the_sweep_age_is_one_day():
    assert SELFIE_MAX_AGE == timedelta(days=1)


def test_the_sweep_needs_an_aware_time(blob_server):
    with pytest.raises(ValueError):
        asyncio.run(inbox(blob_server).sweep(blob_server.now.replace(tzinfo=None)))


def test_discard_deletes_the_selfie_without_reading_it(blob_server):
    blob_server.put(SELFIE, b"jpeg")

    asyncio.run(inbox(blob_server).discard(SELFIE, OWNER))

    assert blob_server.deleted == [SELFIE]
    assert blob_server.blobs == {}
    # no download from the store's delivery host
    assert not [
        r
        for r in blob_server.requests
        if r.url.host.endswith(".private.blob.vercel-storage.com")
    ]


@pytest.mark.parametrize(
    "pathname",
    [
        f"selfies/user_someoneelse/{SELFIE.rsplit('/', 1)[1]}",
        f"selfies/{OWNER}/nested/name",
        f"conversations/{OWNER}/c1/crop.png",
    ],
)
def test_discard_leaves_a_path_outside_the_owners_selfies_alone(blob_server, pathname):
    blob_server.put(pathname, b"jpeg")

    asyncio.run(inbox(blob_server).discard(pathname, OWNER))

    assert blob_server.requests == []
    assert pathname in blob_server.blobs


def test_a_failed_discard_is_an_upstream_error_that_leaks_nothing(blob_server):
    blob_server.put(SELFIE, b"jpeg")
    blob_server.delete_error = 503

    with pytest.raises(UpstreamError) as raised:
        asyncio.run(inbox(blob_server).discard(SELFIE, OWNER))

    _assert_leaks_nothing(raised.value, blob_server)


def test_delete_all_deletes_every_selfie_of_the_owner_only(blob_server):
    blob_server.page_limit = 2
    mine = [f"selfies/{OWNER}/{n}.jpg" for n in range(5)]
    for name in mine:
        blob_server.put(name)
    kept = [
        f"selfies/{OWNER}x/a.jpg",
        "selfies/user_someoneelse/a.jpg",
        f"conversations/{OWNER}/c1/crop.png",
    ]
    for name in kept:
        blob_server.put(name)

    asyncio.run(inbox(blob_server).delete_all(OWNER))

    assert sorted(blob_server.deleted) == sorted(mine)
    assert sorted(blob_server.blobs) == sorted(kept)


def test_delete_all_with_nothing_stored_sends_no_delete(blob_server):
    asyncio.run(inbox(blob_server).delete_all(OWNER))

    assert blob_server.delete_batches == []


@pytest.mark.parametrize("owner", ["", "a/b", ".", ".."])
def test_delete_all_refuses_an_owner_that_is_not_one_path_segment(blob_server, owner):
    blob_server.put(SELFIE)

    with pytest.raises(ValueError):
        asyncio.run(inbox(blob_server).delete_all(owner))

    assert blob_server.requests == []


def test_a_failed_delete_all_is_an_upstream_error_that_leaks_nothing(blob_server):
    blob_server.put(SELFIE)
    blob_server.delete_error = 503

    with pytest.raises(UpstreamError) as raised:
        asyncio.run(inbox(blob_server).delete_all(OWNER))

    _assert_leaks_nothing(raised.value, blob_server)


def _assert_leaks_nothing(error: Exception, server) -> None:
    message = str(error)
    for leak in (OIDC_TOKEN, "https://", "blob.vercel-storage.com", server.store_id):
        assert leak not in message
    assert OWNER not in message
    assert error.__cause__ is None
