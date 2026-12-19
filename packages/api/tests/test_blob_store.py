import asyncio

import httpx
import pytest
from coolhunter_api.application.ports import ConversationBlobs
from coolhunter_api.infrastructure.blob_store import (
    BlobConnection,
    BlobConversationBlobs,
    BlobNotConfigured,
)
from coolhunter_api.infrastructure.vercel_oidc import OIDC_TOKEN_ENV, request_oidc_token
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import OTHER_USER, USER

OIDC_TOKEN = "oidc.header.payload"
SECRET = "s3cr3tPart"


def rw_token(server) -> str:
    return f"vercel_blob_rw_{server.store_id}_{SECRET}"


def connection(server, **kwargs) -> BlobConnection:
    kwargs.setdefault("store_id", server.store_id)
    kwargs.setdefault("token_source", lambda: OIDC_TOKEN)
    return BlobConnection(client_factory=server.client, **kwargs)


def store(server, **kwargs) -> BlobConversationBlobs:
    return BlobConversationBlobs(connection(server, **kwargs))


def test_it_is_a_conversation_blobs_port(blob_server):
    assert isinstance(store(blob_server), ConversationBlobs)


def test_deleting_a_conversation_deletes_only_its_files(blob_server):
    for name in [
        f"conversations/{USER}/c1/crop-1.png",
        f"conversations/{USER}/c1/boxed.jpg",
        f"conversations/{USER}/c10/crop-1.png",
        f"conversations/{USER}/c2/crop-1.png",
        f"conversations/{OTHER_USER}/c1/crop-1.png",
        f"selfies/{USER}/one",
    ]:
        blob_server.put(name)

    asyncio.run(store(blob_server).delete_conversation(USER, "c1"))

    assert sorted(blob_server.deleted) == [
        f"conversations/{USER}/c1/boxed.jpg",
        f"conversations/{USER}/c1/crop-1.png",
    ]
    assert f"conversations/{USER}/c10/crop-1.png" in blob_server.blobs


def test_deleting_a_user_deletes_every_conversation_of_theirs_only(blob_server):
    for name in [
        f"conversations/{USER}/c1/crop-1.png",
        f"conversations/{USER}/c2/crop-1.png",
        f"conversations/{OTHER_USER}/c1/crop-1.png",
        f"selfies/{USER}/one",
    ]:
        blob_server.put(name)

    asyncio.run(store(blob_server).delete_user(USER))

    assert sorted(blob_server.blobs) == [
        f"conversations/{OTHER_USER}/c1/crop-1.png",
        f"selfies/{USER}/one",
    ]


def test_every_page_of_the_listing_is_deleted(blob_server):
    blob_server.page_limit = 2
    for n in range(5):
        blob_server.put(f"conversations/{USER}/c1/crop-{n}.png")

    asyncio.run(store(blob_server).delete_conversation(USER, "c1"))

    assert blob_server.blobs == {}
    assert len(blob_server.deleted) == 5


def test_deletes_go_in_batches_of_at_most_a_thousand(blob_server):
    for n in range(1001):
        blob_server.put(f"conversations/{USER}/c1/crop-{n:04}.png")

    asyncio.run(store(blob_server).delete_user(USER))

    assert [len(batch) for batch in blob_server.delete_batches] == [1000, 1]
    assert blob_server.blobs == {}


def test_nothing_stored_is_fine_and_sends_no_delete(blob_server):
    asyncio.run(store(blob_server).delete_conversation(USER, "c1"))
    asyncio.run(store(blob_server).delete_user(USER))

    assert blob_server.delete_batches == []


def test_deleting_twice_is_fine(blob_server):
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blobs = store(blob_server)

    asyncio.run(blobs.delete_conversation(USER, "c1"))
    asyncio.run(blobs.delete_conversation(USER, "c1"))

    assert blob_server.blobs == {}


@pytest.mark.parametrize("bad", ["", "a/b", ".", "..", "x/"])
def test_a_key_that_is_not_one_path_segment_is_refused(blob_server, bad):
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blobs = store(blob_server)

    with pytest.raises(ValueError):
        asyncio.run(blobs.delete_user(bad))
    with pytest.raises(ValueError):
        asyncio.run(blobs.delete_conversation(bad, "c1"))
    with pytest.raises(ValueError):
        asyncio.run(blobs.delete_conversation(USER, bad))

    assert blob_server.requests == []


@pytest.mark.parametrize(
    "error",
    [500, 403, httpx.ConnectError("cannot reach https://vercel.com/api/blob/delete")],
)
def test_a_failed_delete_is_an_upstream_error_that_leaks_nothing(blob_server, error):
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blob_server.delete_error = error

    with pytest.raises(UpstreamError) as raised:
        asyncio.run(store(blob_server).delete_conversation(USER, "c1"))

    message = str(raised.value)
    for leak in (OIDC_TOKEN, "https://", "vercel.com", blob_server.store_id, USER):
        assert leak not in message
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


def test_oidc_requests_carry_the_token_and_the_store_id(blob_server):
    blob_server.put(f"conversations/{USER}/c1/crop.png")

    asyncio.run(store(blob_server).delete_user(USER))

    for request in blob_server.requests:
        assert request.headers["authorization"] == f"Bearer {OIDC_TOKEN}"
        assert request.headers["x-vercel-blob-store-id"] == blob_server.store_id


def test_a_rotated_oidc_token_is_used_by_the_next_operation(blob_server):
    current = ["first"]
    blobs = store(blob_server, token_source=lambda: current[0])
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blob_server.put(f"conversations/{USER}/c2/crop.png")

    asyncio.run(blobs.delete_conversation(USER, "c1"))
    current[0] = "second"
    asyncio.run(blobs.delete_conversation(USER, "c2"))

    seen = {r.headers["authorization"] for r in blob_server.requests}
    assert seen == {"Bearer first", "Bearer second"}


def test_the_default_token_source_reads_the_request_token(blob_server):
    blobs = BlobConversationBlobs(
        BlobConnection(
            store_id=blob_server.store_id,
            environ={OIDC_TOKEN_ENV: "env-token"},
            client_factory=blob_server.client,
        )
    )

    async def in_a_request() -> None:
        with request_oidc_token("request-token"):
            await blobs.delete_user(USER)

    asyncio.run(in_a_request())

    assert blob_server.requests[0].headers["authorization"] == "Bearer request-token"


def test_a_read_write_token_wins_over_oidc(blob_server):
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blobs = store(blob_server, store_id=None, read_write_token=rw_token(blob_server))

    asyncio.run(blobs.delete_user(USER))

    for request in blob_server.requests:
        assert request.headers["authorization"] == f"Bearer {rw_token(blob_server)}"
        assert "x-vercel-blob-store-id" not in request.headers
    assert blob_server.blobs == {}


def test_without_a_token_or_a_store_id_building_fails_clearly():
    with pytest.raises(BlobNotConfigured) as raised:
        BlobConnection(store_id=None, read_write_token=None)

    assert "BLOB_STORE_ID" in str(raised.value)


def test_a_malformed_read_write_token_fails_without_echoing_it():
    with pytest.raises(BlobNotConfigured) as raised:
        BlobConnection(read_write_token=f"not-a-blob-token-{SECRET}")

    assert SECRET not in str(raised.value)


def test_a_missing_oidc_token_at_call_time_is_an_upstream_error(blob_server):
    blobs = store(blob_server, token_source=lambda: None)

    with pytest.raises(UpstreamError):
        asyncio.run(blobs.delete_user(USER))

    assert blob_server.requests == []


def test_built_from_settings(shopper_blob_env, blob_server):
    shopper_blob_env.setenv("COOLHUNTER_BLOB_STORE_ID", f"store_{blob_server.store_id}")
    settings = Settings(_env_file=None)
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blobs = BlobConversationBlobs(
        BlobConnection.from_settings(
            settings, token_source=lambda: OIDC_TOKEN, client_factory=blob_server.client
        )
    )

    asyncio.run(blobs.delete_user(USER))

    assert blob_server.blobs == {}


def test_settings_with_a_read_write_token_need_no_store_id(
    shopper_blob_env, blob_server
):
    shopper_blob_env.setenv("COOLHUNTER_BLOB_READ_WRITE_TOKEN", rw_token(blob_server))
    blob_server.put(f"conversations/{USER}/c1/crop.png")
    blobs = BlobConversationBlobs(
        BlobConnection.from_settings(
            Settings(_env_file=None), client_factory=blob_server.client
        )
    )

    asyncio.run(blobs.delete_user(USER))

    assert blob_server.blobs == {}


@pytest.fixture
def shopper_blob_env(clean_env):
    for name in ["BLOB_STORE_ID", "BLOB_READ_WRITE_TOKEN", OIDC_TOKEN_ENV]:
        clean_env.delenv(name, raising=False)
    return clean_env
