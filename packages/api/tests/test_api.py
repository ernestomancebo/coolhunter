import asyncio
import io
import json
from datetime import UTC, datetime
from pathlib import Path

import fakeredis
import httpx
import pytest
from coolhunter_api.application.ports import Finding, FoundGarment
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.domain.garment import Association, Garment, PersonGarment
from coolhunter_api.domain.photo import Box, Person
from coolhunter_api.entrypoints.api import create_app
from coolhunter_api.entrypoints.guard import FRAMING_SLACK
from coolhunter_api.platform.errors import SearchCapExhausted
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakePersonDescriber,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryConversationStore,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_listing,
)
from dependency_injector import providers
from PIL import Image
from starlette.requests import Request


class StartableQuota(InMemoryQuotaStore):
    async def start(self):
        pass

    async def close(self):
        pass


def png(size=(64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (9, 9, 9)).save(buffer, "PNG")
    return buffer.getvalue()


def make_container(fake, finder=None, search=None, **settings):
    clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
    container = ApplicationContainer()
    container.platform.settings.override(Settings(_env_file=None, **settings))
    container.adapters.finder.override(
        finder or FakeGarmentFinder(fake_finding(fake, 1, 2, 1))
    )
    container.adapters.describer.override(FakeDescriber(default="a red coat"))
    listings = tuple(fake_listing(fake, i) for i in (1, 2))
    container.adapters.shopping_search.override(
        search or FakeShoppingSearch(default=listings)
    )
    container.adapters.thumbnail_fetcher.override(
        FakeThumbnailFetcher({x.thumbnail_url: fake.binary(32) for x in listings})
    )
    container.adapters.embedders.override([FakeEmbedder()])
    container.adapters.refiner.override(FakeRefiner())
    container.adapters.cache.override(InMemoryCache(clock))
    container.adapters.crop_store.override(InMemoryCropStore(clock))
    container.adapters.quota_store.override(StartableQuota())
    container.adapters.conversation_store.override(InMemoryConversationStore())
    container.adapters.redis_client.override(
        providers.Object(fakeredis.FakeAsyncRedis())
    )
    return container


def call(container, method, path, **kwargs):
    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://t"
            ) as client:
                return await client.request(method, path, **kwargs)

    return asyncio.run(run())


def post(container, data=None, field="photo", name="holiday-me.png"):
    data = png() if data is None else data
    return call(
        container, "POST", "/v1/match", files={field: (name, data, "image/png")}
    )


def test_match_returns_the_schema(clean_env, fake):
    response = post(make_container(fake))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"people", "unassigned", "notes", "versions"}
    person = body["people"][0]
    assert set(person) == {"person", "garments"}
    assert set(person["person"]) == {"index", "box", "score"}
    garment = person["garments"][0]
    assert set(garment) == {
        "id", "class", "score", "box", "polygon", "region",
        "association", "description", "matches",
    }  # fmt: skip
    assert garment["description"] == "a red coat"
    assert set(garment["matches"][0]) == {
        "title", "price", "currency", "merchant", "thumbnail_url", "link", "score",
    }  # fmt: skip
    assert isinstance(garment["matches"][0]["price"], str)
    assert body["versions"]["segmenter"] == "fake-finder"
    assert body["versions"]["embedders"] == [{"name": "fake", "revision": "r0"}]
    assert len(body["unassigned"]) == 1


def test_response_has_no_crop_refs_or_bytes(clean_env, fake):
    response = post(make_container(fake), name="secret-file-name.png")

    assert "crop_ref" not in response.text
    assert "crop_hash" not in response.text
    assert "PNG" not in response.text
    assert "secret-file-name" not in response.text
    assert json.loads(response.text)


def test_non_image_upload_is_422(clean_env, fake):
    response = post(make_container(fake), data=b"hello")

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "invalid-photo", "title": "Invalid photo", "status": 422, "detail": "",
    }  # fmt: skip


def test_oversize_bytes_is_413(clean_env, fake):
    response = post(make_container(fake, upload_max_bytes=100))

    assert response.status_code == 413
    assert response.json()["type"] == "photo-too-large"


def test_oversize_pixels_is_413(clean_env, fake):
    response = post(make_container(fake, upload_max_pixels=1000))

    assert response.status_code == 413
    assert response.json()["type"] == "photo-too-large"


def test_exif_rotation_is_applied_before_find(clean_env, fake):
    finder = FakeGarmentFinder(fake_finding(fake, 1, 1, 0))
    exif = Image.Exif()
    exif[0x0112] = 6
    buffer = io.BytesIO()
    Image.new("RGB", (80, 40)).save(buffer, "JPEG", exif=exif)

    response = post(make_container(fake, finder=finder), data=buffer.getvalue())

    assert response.status_code == 200
    (photo,) = finder.calls
    assert (photo.width, photo.height) == (40, 80)
    assert photo.media_type == "image/png"


def test_heic_upload_is_converted_to_png(clean_env, fake):
    finder = FakeGarmentFinder(fake_finding(fake, 1, 1, 0))
    heic = (Path(__file__).parent / "fixtures" / "plain.heic").read_bytes()

    response = call(
        make_container(fake, finder=finder),
        "POST",
        "/v1/match",
        files={"photo": ("IMG_0001.HEIC", heic, "image/heic")},
    )

    assert response.status_code == 200
    (photo,) = finder.calls
    assert photo.media_type == "image/png"
    assert photo.content.startswith(b"\x89PNG")
    assert (photo.width, photo.height) == (64, 48)


def test_metadata_is_dropped(clean_env, fake):
    finder = FakeGarmentFinder(fake_finding(fake, 1, 1, 0))
    exif = Image.Exif()
    exif[0x010F] = "Camera Maker"
    buffer = io.BytesIO()
    Image.new("RGB", (80, 40)).save(buffer, "JPEG", exif=exif)

    post(make_container(fake, finder=finder), data=buffer.getvalue())

    (photo,) = finder.calls
    sent = Image.open(io.BytesIO(photo.content))
    assert not sent.getexif()
    assert sent.info == {}
    assert b"Camera Maker" not in photo.content


def test_cap_exhausted_is_503_problem_json(clean_env, fake):
    finder = FakeGarmentFinder(error=SearchCapExhausted("leak-me"))

    response = post(make_container(fake, finder=finder))

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "search-cap-exhausted",
        "title": "Search cap exhausted",
        "status": 503,
        "detail": "",
    }
    assert "leak-me" not in response.text


def test_unexpected_error_is_500_without_detail(clean_env, fake):
    finder = FakeGarmentFinder(error=ValueError("secret detail"))

    response = post(make_container(fake, finder=finder))

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "internal-error", "title": "Internal error", "status": 500, "detail": "",
    }  # fmt: skip
    assert "secret" not in response.text


def test_zero_garments_is_200_with_note(clean_env, fake):
    finder = FakeGarmentFinder(
        Finding(people=(), garments=(), notes=("no garments found",))
    )

    response = post(make_container(fake, finder=finder))

    assert response.status_code == 200
    body = response.json()
    assert body["people"] == [] and body["unassigned"] == []
    assert body["notes"] == ["no garments found"]


def test_missing_photo_field_is_422(clean_env, fake):
    response = post(make_container(fake), field="other")

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "invalid-request", "title": "Invalid request", "status": 422, "detail": "",
    }  # fmt: skip


def test_healthz(clean_env, fake):
    response = call(make_container(fake), "GET", "/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


class _FakeRedisFactory:
    @staticmethod
    def from_url(url, **kwargs):
        return fakeredis.FakeAsyncRedis()


def _real_adapters_container(tmp_path, monkeypatch, redis_client, **settings):
    """Real finder and Redis providers (so the boot checks run), a stub search.

    The real Redis provider builds `redis_client` (patched into the factory), so the
    ping runs against it without a network.
    """

    class Factory:
        @staticmethod
        def from_url(url, **kwargs):
            return redis_client

    monkeypatch.setattr("coolhunter_api.infrastructure.container.Redis", Factory)
    container = ApplicationContainer()
    container.platform.settings.override(
        Settings(_env_file=None, quota_db_path=tmp_path / "q.db", **settings)
    )
    container.adapters.shopping_search.override(FakeShoppingSearch())
    container.adapters.quota_store.override(StartableQuota())
    container.adapters.conversation_store.override(InMemoryConversationStore())
    return container


def _start(container):
    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run())


def _weights(tmp_path):
    path = tmp_path / "w.pt"
    path.write_bytes(b"w")
    return path


def test_missing_segmenter_weights_fail_startup(clean_env, tmp_path):
    container = _real_adapters_container(
        tmp_path,
        clean_env,
        fakeredis.FakeAsyncRedis(),
        segmenter_weights=Path("nowhere/segmenter.pt"),
        person_weights=_weights(tmp_path),
    )
    with pytest.raises(RuntimeError, match="segmenter weights") as raised:
        _start(container)
    assert "nowhere/segmenter.pt" in str(raised.value)


def test_missing_person_weights_fail_startup(clean_env, tmp_path):
    container = _real_adapters_container(
        tmp_path,
        clean_env,
        fakeredis.FakeAsyncRedis(),
        segmenter_weights=_weights(tmp_path),
        person_weights=Path("nowhere/person.pt"),
    )
    with pytest.raises(RuntimeError, match="person weights"):
        _start(container)


def test_present_weights_and_redis_start(clean_env, tmp_path):
    weights = _weights(tmp_path)
    container = _real_adapters_container(
        tmp_path,
        clean_env,
        fakeredis.FakeAsyncRedis(),
        segmenter_weights=weights,
        person_weights=weights,
    )
    _start(container)


def test_unreachable_redis_fails_startup_without_the_url(clean_env, tmp_path):
    weights = _weights(tmp_path)

    class Down:
        async def ping(self):
            raise ConnectionError("cannot connect to redis://:pw@secret-host:6379")

        async def aclose(self):
            pass

    container = _real_adapters_container(
        tmp_path,
        clean_env,
        Down(),
        segmenter_weights=weights,
        person_weights=weights,
        redis_url="redis://:pw@secret-host:6379/0",
    )
    with pytest.raises(RuntimeError, match="cannot reach Redis") as raised:
        _start(container)
    assert "secret-host" not in str(raised.value)
    assert "pw" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_overridden_adapters_skip_the_boot_checks(clean_env, fake):
    # make_container overrides the finder and the Redis client: no weights, no ping.
    assert call(make_container(fake), "GET", "/healthz").status_code == 200


def test_startup_configures_logging(clean_env, fake):
    seen = []
    clean_env.setattr("coolhunter_api.entrypoints.api.configure_logging", seen.append)
    call(make_container(fake, log_level="WARNING"), "GET", "/healthz")
    assert seen == ["WARNING"]


def test_missing_serpapi_key_fails_startup_with_clear_message(clean_env, tmp_path):
    container = ApplicationContainer()
    container.platform.settings.override(
        Settings(_env_file=None, quota_db_path=tmp_path / "q.db")
    )

    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(RuntimeError, match="COOLHUNTER_SERPAPI_KEY"):
        asyncio.run(run())


def test_app_builds_a_fresh_container_per_app(clean_env, tmp_path):
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"w")
    clean_env.setenv("COOLHUNTER_SERPAPI_KEY", "k")
    clean_env.setenv("COOLHUNTER_QUOTA_DB_PATH", str(tmp_path / "q.db"))
    clean_env.setenv("COOLHUNTER_SEGMENTER_WEIGHTS", str(weights))
    clean_env.setenv("COOLHUNTER_PERSON_WEIGHTS", str(weights))
    clean_env.setattr(
        "coolhunter_api.infrastructure.container.Redis", _FakeRedisFactory
    )

    async def run():
        containers = []
        for _ in range(2):
            app = create_app()
            async with app.router.lifespan_context(app):
                containers.append(app.state.container)
        return containers

    first, second = asyncio.run(run())

    assert first is not second
    assert first.adapters.http_client() is not second.adapters.http_client()


def test_import_main_has_no_side_effects(clean_env):
    import subprocess
    import sys

    code = (
        "import sys; import coolhunter_api.entrypoints.main as m;"
        "assert m.app is not None;"
        "assert 'torch' not in sys.modules and 'ultralytics' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        cwd="/",
    )

    assert result.returncode == 0, result.stderr


BOUNDARY = "xBOUNDARYx"
HEADERS = {"content-type": f"multipart/form-data; boundary={BOUNDARY}"}


def _spy_on_form_parsing(monkeypatch):
    entered = []
    real = Request.form

    def spy(self, *args, **kwargs):
        entered.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr("starlette.requests.Request.form", spy)
    return entered


def _multipart(photo: bytes, pad: bytes) -> bytes:
    """A VALID small photo plus a padding part: without the guard this is a 200."""
    return (
        (
            f"--{BOUNDARY}\r\nContent-Disposition: form-data; "
            'name="photo"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'
        ).encode()
        + photo
        + (
            f'\r\n--{BOUNDARY}\r\nContent-Disposition: form-data; name="pad"\r\n\r\n'
        ).encode()
        + pad
        + f"\r\n--{BOUNDARY}--\r\n".encode()
    )


def _assert_problem(response, status, slug):
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == slug
    assert body["status"] == status
    assert body["detail"] == ""
    return body


def test_oversize_declared_length_is_413_before_the_form_is_parsed(
    clean_env, fake, monkeypatch
):
    finder = FakeGarmentFinder(fake_finding(fake, 1, 1, 0))
    entered = _spy_on_form_parsing(monkeypatch)
    body = _multipart(png(), b"p" * (FRAMING_SLACK + 20_000))

    response = call(
        make_container(fake, finder=finder, upload_max_bytes=10_000),
        "POST",
        "/v1/match",
        content=body,
        headers=HEADERS,
    )

    _assert_problem(response, 413, "photo-too-large")
    assert entered == []
    assert finder.calls == []


def test_oversize_chunked_body_is_cut_off(clean_env, fake, monkeypatch):
    finder = FakeGarmentFinder(fake_finding(fake, 1, 1, 0))
    pulled = []
    chunk, total = 1000, 400
    limit = 1000 + FRAMING_SLACK
    photo_part = _multipart(png(), b"")[: -len(f"\r\n--{BOUNDARY}--\r\n")]

    async def chunks():
        yield (
            photo_part
            + (
                f'\r\n--{BOUNDARY}\r\nContent-Disposition: form-data; name="pad"\r\n\r\n'
            ).encode()
        )
        for _ in range(total):
            pulled.append(1)
            yield b"p" * chunk
        yield f"\r\n--{BOUNDARY}--\r\n".encode()

    response = call(
        make_container(fake, finder=finder, upload_max_bytes=1000),
        "POST",
        "/v1/match",
        content=chunks(),
        headers=HEADERS,
    )

    _assert_problem(response, 413, "photo-too-large")
    assert len(pulled) <= limit // chunk + 2  # not the whole generator
    assert finder.calls == []


def test_five_form_fields_are_refused_without_echo(clean_env, fake):
    fields = {f"f{i}": f"secret-value-{i}" for i in range(5)}
    response = call(
        make_container(fake),
        "POST",
        "/v1/match",
        data=fields,
        files={"photo": ("a.png", png(), "image/png")},
    )

    _assert_problem(response, 400, "invalid-request")
    assert "secret-value" not in response.text


def test_unknown_route_is_problem_json(clean_env, fake):
    body = _assert_problem(call(make_container(fake), "GET", "/nope"), 404, "not-found")
    assert body["title"] == "Not found"


def test_wrong_method_is_problem_json(clean_env, fake):
    response = call(make_container(fake), "GET", "/v1/match")

    _assert_problem(response, 405, "method-not-allowed")
    assert response.headers["allow"] == "POST"


def test_malformed_multipart_is_problem_json_without_echo(clean_env, fake):
    junk = b"--" + BOUNDARY.encode() + b"\r\nthis-is-secret-junk no headers"
    response = call(
        make_container(fake), "POST", "/v1/match", content=junk, headers=HEADERS
    )

    assert response.status_code in (400, 422)
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["detail"] == ""
    assert "secret-junk" not in response.text


def test_more_than_one_file_is_refused(clean_env, fake):
    files = [
        ("photo", ("a.png", png(), "image/png")),
        ("photo", ("b.png", png(), "image/png")),
    ]
    response = call(make_container(fake), "POST", "/v1/match", files=files)

    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.status_code == 400


def _drive_raising(container, patch):
    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            patch()
            transport = httpx.ASGITransport(app=app)  # raise_app_exceptions=True
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                return await c.post(
                    "/v1/match", files={"photo": ("a.png", png(), "image/png")}
                )

    return asyncio.run(run())


def test_error_outside_the_route_is_500_not_reraised_and_type_only_logged(
    clean_env, fake, monkeypatch, capsys
):
    async def broken(self, *args, **kwargs):
        raise RuntimeError("secret-detail")

    response = _drive_raising(
        make_container(fake),
        lambda: monkeypatch.setattr("starlette.requests.Request.form", broken),
    )

    body = _assert_problem(response, 500, "internal-error")
    assert body["title"] == "Internal error"
    out = capsys.readouterr()
    assert "RuntimeError" in out.out + out.err
    assert "secret-detail" not in out.out + out.err
    assert "secret-detail" not in response.text


# the person describer: privacy guard (ADR 0006) and the run with it on


def _boot(container):
    async def run():
        app = create_app(container)
        async with app.router.lifespan_context(app):
            return app

    return asyncio.run(run())


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:11434/v1", "http://localhost:11434/v1", "http://[::1]:11434/v1"],
)
def test_person_describer_on_a_loopback_vlm_boots(clean_env, fake, url):
    app = _boot(make_container(fake, person_describer_enabled=True, vlm_base_url=url))
    assert app.state.graph is not None


@pytest.mark.parametrize(
    "url", ["https://api.example.com/v1", "http://192.168.1.20:11434/v1"]
)
def test_person_describer_on_a_remote_vlm_fails_startup(clean_env, fake, url):
    container = make_container(fake, person_describer_enabled=True, vlm_base_url=url)
    with pytest.raises(RuntimeError, match="not loopback") as raised:
        _boot(container)
    assert "example.com" not in str(raised.value)
    assert "192.168" not in str(raised.value)


def test_person_describer_off_does_not_check_the_vlm_host(clean_env, fake):
    app = _boot(make_container(fake, vlm_base_url="https://api.example.com/v1"))
    assert app.state.graph is not None


def _classed_finder():
    def garment(id, cls, person):
        association = (
            Association(status="assigned", person=0, share=1.0, reason="inside")
            if person
            else Association(status="unknown", person=None, share=0.0, reason="none")
        )
        return FoundGarment(
            garment=Garment(
                id=id,
                class_name=cls,
                score=0.9 if person else 0.5,
                box=Box(x1=5, y1=5, x2=30, y2=30),
                polygon=((5.0, 5.0), (30.0, 5.0), (30.0, 30.0)),
                region="upper",
                association=association,
            ),
            crop=id.encode() * 8,
        )

    person = Person(index=0, box=Box(x1=2, y1=2, x2=40, y2=44), score=0.9)
    return FakeGarmentFinder(
        Finding(
            people=(person,),
            garments=(garment("g0", "top", True), garment("g1", "top", False)),
            notes=(),
        )
    )


def test_match_with_the_person_describer_on(clean_env, fake):
    container = make_container(
        fake, finder=_classed_finder(), person_describer_enabled=True
    )
    people = FakePersonDescriber(
        default=[
            PersonGarment(
                class_name="top", text="linen shirt, white", visibility="clear"
            )
        ]
    )
    container.adapters.person_describer.override(people)

    response = post(container)

    assert response.status_code == 200
    body = response.json()
    assert body["people"][0]["garments"][0]["description"] == "linen shirt, white"
    # no person: the per-garment describer
    assert body["unassigned"][0]["description"] == "a red coat"
    assert len(people.calls) == 1  # the real cropper made a readable crop


def test_match_with_the_person_describer_off_never_calls_it(clean_env, fake):
    container = make_container(fake, finder=_classed_finder())
    people = FakePersonDescriber()
    container.adapters.person_describer.override(people)

    body = post(container).json()

    assert body["people"][0]["garments"][0]["description"] == "a red coat"
    assert people.calls == []


# the chat model: a remote endpoint needs a key, a loopback one does not


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:11434/v1", "http://localhost:11434/v1", "http://[::1]:11434/v1"],
)
def test_chat_on_a_loopback_model_boots_without_a_key(clean_env, fake, url):
    app = _boot(make_container(fake, chat_enabled=True, chat_base_url=url))
    assert app.state.graph is not None


@pytest.mark.parametrize("key", [None, ""])
def test_chat_on_a_remote_model_without_a_key_fails_startup(clean_env, fake, key):
    container = make_container(
        fake,
        chat_enabled=True,
        chat_base_url="https://openrouter.ai/api/v1",
        chat_api_key=key,
    )
    with pytest.raises(RuntimeError, match="chat api key missing") as raised:
        _boot(container)
    assert "openrouter" not in str(raised.value)


def test_chat_on_a_remote_model_with_a_key_boots(clean_env, fake):
    container = make_container(
        fake,
        chat_enabled=True,
        chat_base_url="https://openrouter.ai/api/v1",
        chat_api_key="sk-test",
    )
    assert _boot(container).state.graph is not None


def test_chat_off_does_not_check_the_chat_key(clean_env, fake):
    container = make_container(fake, chat_base_url="https://openrouter.ai/api/v1")
    assert _boot(container).state.graph is not None


# Keiki with chat: the processor gets the store, the agent and per-turn tools


def _keiki_chat_container(fake, **over):
    from coolhunter_api.testing import ScriptedChatAgent

    container = make_container(
        fake,
        keiki_enabled=True,
        keiki_signing_secret="placeholder-signing-secret",
        keiki_conversation_id="placeholder-conversation",
        **over,
    )
    container.adapters.chat_agent.override(ScriptedChatAgent())
    return container


def test_keiki_with_chat_wires_the_store_agent_and_fresh_tools(clean_env, fake):
    from coolhunter_api.application.chat_tools import ChatTools

    container = _keiki_chat_container(fake, chat_enabled=True, monthly_search_cap=7)
    app = _boot(container)
    wiring = app.state.keiki_processor._chat
    assert wiring.store is container.adapters.conversation_store()
    assert wiring.agent is container.adapters.chat_agent()
    first, second = wiring.tools("k1"), wiring.tools("k2")
    assert isinstance(first, ChatTools) and first is not second
    assert first._key == "k1" and first._max_searches == 2
    assert first._monthly_cap == 7 and first._quota is container.adapters.quota_store()
    search = first._search
    assert search._quota is container.adapters.quota_store()
    assert search._clock is not None and search._monthly_cap == 7


def test_keiki_without_chat_has_no_chat_wiring(clean_env, fake):
    app = _boot(_keiki_chat_container(fake))
    assert app.state.keiki_processor._chat is None


def test_keiki_with_chat_needs_the_signing_secret(clean_env, fake):
    container = _keiki_chat_container(fake, chat_enabled=True)
    container.platform.settings.override(
        Settings(_env_file=None, keiki_enabled=True, chat_enabled=True)
    )
    with pytest.raises(RuntimeError, match="keiki signing secret missing"):
        _boot(container)
