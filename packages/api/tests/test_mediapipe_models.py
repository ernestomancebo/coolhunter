"""The MediaPipe model manifest and its checksummed fetch."""

import hashlib

import httpx
import pytest
from coolhunter_api.entrypoints import fetch_models
from coolhunter_api.infrastructure.mediapipe_models import (
    FACE_LANDMARKER,
    GARMENT_CUTOUT,
    MODELS,
    SELFIE_SEGMENTER,
    ChecksumMismatch,
    ModelFile,
    fetch,
    is_fetched,
)
from coolhunter_api.platform.settings import Settings

BODY = b"model bytes " * 100


def _model(body: bytes = BODY) -> ModelFile:
    return ModelFile(
        name="tiny.task",
        url="https://storage.googleapis.com/mediapipe-models/tiny/1/tiny.task",
        sha256=hashlib.sha256(body).hexdigest(),
        size=len(body),
    )


def _client(body: bytes, calls: list[str] | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_the_manifest_pins_official_urls_and_sha256():
    assert MODELS == (SELFIE_SEGMENTER, FACE_LANDMARKER, GARMENT_CUTOUT)
    assert GARMENT_CUTOUT.url == (
        "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
    )
    assert GARMENT_CUTOUT.size == 4_574_861
    assert GARMENT_CUTOUT.sha256.startswith("309c8469258dda74")
    for model in (SELFIE_SEGMENTER, FACE_LANDMARKER):
        assert model.url.startswith("https://storage.googleapis.com/mediapipe-models/")
        assert model.url.endswith("/" + model.name)
        assert "/latest/" not in model.url
        assert len(model.sha256) == 64
        int(model.sha256, 16)
        assert model.size > 0


def test_fetch_downloads_verifies_and_writes(tmp_path):
    target = tmp_path / "nested" / "tiny.task"
    with _client(BODY) as client:
        assert fetch(_model(), target, client) is True
    assert target.read_bytes() == BODY
    assert is_fetched(_model(), target)
    assert not list(target.parent.glob("*.part"))


def test_fetch_follows_the_redirect_a_release_download_answers_with(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "storage.googleapis.com":
            return httpx.Response(302, headers={"location": "https://cdn.test/file"})
        return httpx.Response(200, content=BODY)

    target = tmp_path / "tiny.task"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch(_model(), target, client) is True
    assert target.read_bytes() == BODY


def test_a_checksum_mismatch_raises_and_leaves_nothing(tmp_path):
    target = tmp_path / "tiny.task"
    with _client(b"tampered" + BODY[8:]) as client, pytest.raises(ChecksumMismatch):
        fetch(_model(), target, client)
    assert not target.exists()
    assert not list(tmp_path.iterdir())


def test_an_oversized_download_is_refused(tmp_path):
    target = tmp_path / "tiny.task"
    with _client(BODY + b"extra") as client, pytest.raises(ChecksumMismatch):
        fetch(_model(), target, client)
    assert not list(tmp_path.iterdir())


def test_a_server_error_raises(tmp_path):
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    with client, pytest.raises(httpx.HTTPStatusError):
        fetch(_model(), tmp_path / "tiny.task", client)


def test_a_verified_file_is_not_downloaded_again(tmp_path):
    target = tmp_path / "tiny.task"
    target.write_bytes(BODY)
    calls: list[str] = []
    with _client(BODY, calls) as client:
        assert fetch(_model(), target, client) is False
    assert calls == []


def test_a_corrupt_file_is_replaced(tmp_path):
    target = tmp_path / "tiny.task"
    target.write_bytes(b"corrupt")
    assert not is_fetched(_model(), target)
    with _client(BODY) as client:
        assert fetch(_model(), target, client) is True
    assert target.read_bytes() == BODY


def test_fetch_all_writes_each_model_where_settings_say(tmp_path, clean_env):
    settings = Settings(
        _env_file=None,
        selfie_segmenter_weights=tmp_path / "a" / "segmenter.tflite",
        face_landmarker_weights=tmp_path / "b" / "landmarker.task",
        garment_cutout_weights=tmp_path / "c" / "cutout.onnx",
    )
    bodies = {model.url: model.name.encode() for model in MODELS}
    manifest = tuple(
        ModelFile(
            name=model.name,
            url=model.url,
            sha256=hashlib.sha256(bodies[model.url]).hexdigest(),
            size=len(bodies[model.url]),
        )
        for model in MODELS
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=bodies[str(request.url)])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetch_models.fetch_all(settings, client, manifest)

    assert settings.selfie_segmenter_weights.read_bytes() == MODELS[0].name.encode()
    assert settings.face_landmarker_weights.read_bytes() == MODELS[1].name.encode()
    assert settings.garment_cutout_weights.read_bytes() == MODELS[2].name.encode()
