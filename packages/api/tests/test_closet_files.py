"""The closet's pictures: the server's own paths, and the Blob adapter and the
fake behind the same port."""

import asyncio
from datetime import timedelta

import pytest
from coolhunter_api.application.ports import (
    ClosetFiles,
    cutout_path,
    parse_upload_path,
    upload_path,
)
from coolhunter_api.infrastructure.blob_store import BlobConnection
from coolhunter_api.infrastructure.closet_files import BlobClosetFiles
from coolhunter_api.platform.errors import PhotoMissing, PhotoTooLarge, UpstreamError
from coolhunter_api.testing import NOW, InMemoryClosetFiles

ALICE = "a" * 64
BOB = "b" * 64
ID = "0b6f7c1e-3a8e-4bb5-9a43-4f0cbb7d1f52"
OTHER_ID = "7c9a2e10-5b1d-4c3f-8e2a-91d4f6b0a7c3"
MAX_BYTES = 10_000


def files(server, max_bytes: int = MAX_BYTES) -> BlobClosetFiles:
    return BlobClosetFiles(
        BlobConnection(
            store_id=server.store_id,
            token_source=lambda: "oidc.header.payload",
            client_factory=server.client,
        ),
        max_bytes=max_bytes,
    )


def _everything(server):
    for key in (ALICE, BOB):
        for garment_id in (ID, OTHER_ID):
            server.put(upload_path(key, garment_id), b"photo")
            server.put(cutout_path(key, garment_id), b"cutout")
    server.put(f"selfies/{ALICE}/{ID}")
    return set(server.blobs)


def test_the_paths_are_the_servers():
    assert upload_path(ALICE, ID) == f"closet-uploads/{ALICE}/{ID}"
    assert cutout_path(ALICE, ID) == f"closet/{ALICE}/{ID}"
    assert parse_upload_path(upload_path(ALICE, ID), ALICE) == ID


@pytest.mark.parametrize("path", [upload_path, cutout_path])
@pytest.mark.parametrize(
    ("user_key", "garment_id"),
    [
        ("", ID),
        ("..", ID),
        (f"{ALICE}/{BOB}", ID),
        (ALICE, ""),
        (ALICE, ".."),
        (ALICE, f"../{BOB}/{ID}"),
        (ALICE, f"{ID}\n"),
        (ALICE, ID.upper()),
    ],
)
def test_no_path_is_built_from_an_odd_part(path, user_key, garment_id):
    with pytest.raises(ValueError) as refusal:
        path(user_key, garment_id)

    assert ALICE not in str(refusal.value) and ID not in str(refusal.value)


@pytest.mark.parametrize("user_key", ["", ".*", f"{ALICE}/x"])
def test_an_odd_user_key_matches_no_path(user_key):
    assert parse_upload_path(f"closet-uploads/{user_key}/{ID}", user_key) is None


@pytest.mark.parametrize(
    "build", [files, lambda server: InMemoryClosetFiles()], ids=["blob", "memory"]
)
def test_it_is_a_closet_files_port(blob_server, build):
    assert isinstance(build(blob_server), ClosetFiles)


def test_the_photo_is_read_privately_and_kept(blob_server):
    content = bytes(range(256)) * 20
    blob_server.put(upload_path(ALICE, ID), content)

    assert asyncio.run(files(blob_server).photo(ALICE, ID)) == content
    assert blob_server.deleted == []
    download = blob_server.requests[0]
    assert download.url.host.endswith(".private.blob.vercel-storage.com")


@pytest.mark.parametrize("content", [None, b""], ids=["absent", "empty"])
def test_a_missing_photo(blob_server, content):
    if content is not None:
        blob_server.blobs[upload_path(ALICE, ID)] = (content, NOW)

    with pytest.raises(PhotoMissing):
        asyncio.run(files(blob_server).photo(ALICE, ID))


@pytest.mark.parametrize("content_length", [True, False])
def test_photo_over_the_cap_stops_reading(blob_server, content_length):
    blob_server.content_length = content_length
    blob_server.put(upload_path(ALICE, ID), b"x" * (MAX_BYTES * 50))

    with pytest.raises(PhotoTooLarge):
        asyncio.run(files(blob_server).photo(ALICE, ID))

    # refused on the declared size, else long before the 500 chunks are all read
    assert blob_server.chunks_served < 100


def test_a_photo_at_the_cap_is_read(blob_server):
    blob_server.put(upload_path(ALICE, ID), b"x" * MAX_BYTES)

    assert len(asyncio.run(files(blob_server).photo(ALICE, ID))) == MAX_BYTES


def test_a_cutout_is_saved_private_at_its_own_path_and_read_back(blob_server):
    closet = files(blob_server)

    saved = asyncio.run(closet.save_cutout(ALICE, ID, b"webp"))

    assert saved == f"closet/{ALICE}/{ID}"
    (put,) = blob_server.requests
    assert put.url.params["pathname"] == saved
    assert put.headers["x-vercel-blob-access"] == "private"
    assert put.headers["x-content-type"] == "image/webp"
    assert put.headers.get("x-add-random-suffix") != "1"
    assert asyncio.run(closet.cutout(ALICE, ID)) == b"webp"


def test_a_reading_that_runs_again_saves_over_its_own_cutout(blob_server):
    closet = files(blob_server)

    asyncio.run(closet.save_cutout(ALICE, ID, b"first"))
    asyncio.run(closet.save_cutout(ALICE, ID, b"second"))

    assert asyncio.run(closet.cutout(ALICE, ID)) == b"second"


def test_a_missing_cutout(blob_server):
    with pytest.raises(PhotoMissing):
        asyncio.run(files(blob_server).cutout(ALICE, ID))


def test_delete_photo_and_delete_cutout_touch_one_file_each(blob_server):
    stored = _everything(blob_server)
    closet = files(blob_server)

    asyncio.run(closet.delete_photo(ALICE, ID))
    assert set(blob_server.blobs) == stored - {upload_path(ALICE, ID)}

    asyncio.run(closet.delete_cutout(ALICE, ID))
    assert set(blob_server.blobs) == stored - {
        upload_path(ALICE, ID),
        cutout_path(ALICE, ID),
    }
    # gone already is fine
    asyncio.run(closet.delete_photo(ALICE, ID))


def test_delete_cutouts_leaves_the_uploads_and_other_people(blob_server):
    stored = _everything(blob_server)
    blob_server.page_limit = 1

    asyncio.run(files(blob_server).delete_cutouts(ALICE))

    assert set(blob_server.blobs) == stored - {
        cutout_path(ALICE, ID),
        cutout_path(ALICE, OTHER_ID),
    }


def test_delete_all_covers_both_prefixes_and_only_this_person(blob_server):
    stored = _everything(blob_server)
    blob_server.page_limit = 1

    asyncio.run(files(blob_server).delete_all(ALICE))

    assert set(blob_server.blobs) == stored - {
        upload_path(ALICE, ID),
        upload_path(ALICE, OTHER_ID),
        cutout_path(ALICE, ID),
        cutout_path(ALICE, OTHER_ID),
    }


@pytest.mark.parametrize("method", ["delete_all", "delete_cutouts"])
@pytest.mark.parametrize("user_key", ["", "..", f"{ALICE}/x"])
def test_deleting_everything_needs_one_person(blob_server, method, user_key):
    stored = _everything(blob_server)

    with pytest.raises(ValueError):
        asyncio.run(getattr(files(blob_server), method)(user_key))

    assert blob_server.requests == []
    assert set(blob_server.blobs) == stored


def test_uploads_before_names_the_old_uploads_only(blob_server):
    old = NOW - timedelta(days=2)
    blob_server.page_limit = 1
    blob_server.put(upload_path(ALICE, ID), uploaded_at=old)
    blob_server.put(upload_path(BOB, OTHER_ID), uploaded_at=old)
    blob_server.put(upload_path(ALICE, OTHER_ID), uploaded_at=NOW)
    blob_server.put(cutout_path(ALICE, ID), uploaded_at=old)
    blob_server.put(f"closet-uploads/{ALICE}/x/{ID}", uploaded_at=old)

    found = asyncio.run(files(blob_server).uploads_before(NOW - timedelta(days=1)))

    assert sorted(found) == [(ALICE, ID), (BOB, OTHER_ID)]
    with pytest.raises(ValueError):
        asyncio.run(files(blob_server).uploads_before(NOW.replace(tzinfo=None)))


def test_a_blob_failure_names_no_path(blob_server):
    blob_server.download_error = 500

    with pytest.raises(UpstreamError) as failure:
        asyncio.run(files(blob_server).photo(ALICE, ID))

    assert ALICE not in str(failure.value) and ID not in str(failure.value)


def test_the_fake_keeps_the_same_promises():
    async def scenario():
        closet = InMemoryClosetFiles(max_bytes=4)
        for key in (ALICE, BOB):
            closet.put_photo(key, ID, b"jpeg", uploaded_at=NOW - timedelta(days=2))
            await closet.save_cutout(key, ID, b"webp")
        closet.put_photo(ALICE, OTHER_ID, b"too large")
        assert await closet.photo(ALICE, ID) == b"jpeg"
        with pytest.raises(PhotoTooLarge):
            await closet.photo(ALICE, OTHER_ID)
        assert sorted(await closet.uploads_before(NOW)) == [(ALICE, ID), (BOB, ID)]
        await closet.delete_all(ALICE)
        with pytest.raises(PhotoMissing):
            await closet.photo(ALICE, ID)
        with pytest.raises(PhotoMissing):
            await closet.cutout(ALICE, ID)
        assert await closet.photo(BOB, ID) == b"jpeg"
        assert await closet.cutout(BOB, ID) == b"webp"
        await closet.delete_cutouts(BOB)
        assert closet.cutouts == {}
        assert set(closet.photos) == {upload_path(BOB, ID)}

    asyncio.run(scenario())


@pytest.mark.parametrize("content", [b"jpeg", b""], ids=["photo", "empty"])
def test_has_photo_asks_about_this_persons_upload_only(blob_server, content):
    blob_server.blobs[upload_path(ALICE, ID)] = (content, NOW)
    blob_server.put(cutout_path(ALICE, OTHER_ID))
    closet = files(blob_server)

    assert asyncio.run(closet.has_photo(ALICE, ID)) is True
    assert asyncio.run(closet.has_photo(ALICE, OTHER_ID)) is False
    assert asyncio.run(closet.has_photo(BOB, ID)) is False


def test_has_photo_does_not_take_a_failure_for_no_photo(blob_server):
    blob_server.head_error = 500

    with pytest.raises(UpstreamError) as failure:
        asyncio.run(files(blob_server).has_photo(ALICE, ID))

    assert ALICE not in str(failure.value) and ID not in str(failure.value)


STRAYS = (
    f"closet-uploads/{ALICE}/x/{ID}",
    f"closet-uploads/{ALICE}/{ID}.jpg",
    f"closet-uploads/{ALICE}/{ID.upper()}",
    f"closet-uploads/{ID}",
    "closet-uploads/stray",
)
NOT_STRAYS = (
    upload_path(ALICE, ID),
    cutout_path(ALICE, ID),
    f"closet/{ALICE}/odd",
    f"selfies/{ALICE}/odd",
    "closet-uploads-old/odd",
)


def test_stray_uploads_are_the_old_oddly_named_ones_under_the_uploads(blob_server):
    old = NOW - timedelta(days=2)
    blob_server.page_limit = 1
    for path in (*STRAYS, *NOT_STRAYS):
        blob_server.put(path, uploaded_at=old)
    blob_server.put(f"closet-uploads/{ALICE}/new", uploaded_at=NOW)
    closet = files(blob_server)

    deleted = asyncio.run(closet.delete_stray_uploads(NOW - timedelta(days=1)))

    assert deleted == len(STRAYS)
    assert set(blob_server.blobs) == {*NOT_STRAYS, f"closet-uploads/{ALICE}/new"}
    with pytest.raises(ValueError):
        asyncio.run(closet.delete_stray_uploads(NOW.replace(tzinfo=None)))


def test_the_fake_tells_uploads_from_strays_like_the_real_one():
    async def scenario():
        closet = InMemoryClosetFiles()
        old = NOW - timedelta(days=2)
        for path in (*STRAYS, upload_path(ALICE, ID), "closet-uploads-old/odd"):
            closet.photos[path] = (b"x", old)
        closet.photos[f"closet-uploads/{ALICE}/new"] = (b"x", NOW)
        before = NOW - timedelta(days=1)
        assert await closet.uploads_before(before) == ((ALICE, ID),)
        assert await closet.has_photo(ALICE, ID)
        assert not await closet.has_photo(ALICE, OTHER_ID)
        assert await closet.delete_stray_uploads(before) == len(STRAYS)
        assert set(closet.photos) == {
            upload_path(ALICE, ID),
            "closet-uploads-old/odd",
            f"closet-uploads/{ALICE}/new",
        }

    asyncio.run(scenario())


@pytest.mark.parametrize("build", ["blob", "memory"])
def test_cutouts_before_names_the_old_cutouts_only(blob_server, build):
    old = NOW - timedelta(days=2)
    odd = (f"closet/{ALICE}/x/{ID}", "closet/odd", f"closet/{ALICE}/{ID}.webp")
    there = {
        cutout_path(ALICE, ID): old,
        cutout_path(BOB, OTHER_ID): old,
        cutout_path(ALICE, OTHER_ID): NOW,
        upload_path(ALICE, ID): old,
        **dict.fromkeys(odd, old),
    }
    if build == "blob":
        blob_server.page_limit = 1
        closet = files(blob_server)
        for path, when in there.items():
            blob_server.put(path, uploaded_at=when)
    else:
        closet = InMemoryClosetFiles()
        for path, when in there.items():
            if path.startswith("closet/"):
                closet.cutouts[path] = b"x"
                closet.cutout_times[path] = when
            else:
                closet.photos[path] = (b"x", when)

    found = asyncio.run(closet.cutouts_before(NOW - timedelta(days=1)))

    assert sorted(found) == [(ALICE, ID), (BOB, OTHER_ID)]
    with pytest.raises(ValueError):
        asyncio.run(closet.cutouts_before(NOW.replace(tzinfo=None)))
