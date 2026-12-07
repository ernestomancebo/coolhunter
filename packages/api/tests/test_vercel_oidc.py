import asyncio

from coolhunter_api.infrastructure.vercel_oidc import (
    OIDC_TOKEN_ENV,
    OIDC_TOKEN_HEADER,
    oidc_token_source,
    request_oidc_token,
    token_from_headers,
)

ENV_TOKEN = "env.header.payload"
REQUEST_TOKEN = "request.header.payload"


def test_the_header_name_is_the_one_vercel_sends():
    assert OIDC_TOKEN_HEADER == "x-vercel-oidc-token"
    assert OIDC_TOKEN_ENV == "VERCEL_OIDC_TOKEN"


def test_outside_a_request_the_environment_token_is_used():
    source = oidc_token_source({OIDC_TOKEN_ENV: ENV_TOKEN})

    assert source() == ENV_TOKEN


def test_inside_a_request_its_header_token_wins():
    source = oidc_token_source({OIDC_TOKEN_ENV: ENV_TOKEN})

    with request_oidc_token(REQUEST_TOKEN):
        assert source() == REQUEST_TOKEN
    assert source() == ENV_TOKEN


def test_a_request_without_a_token_falls_back_to_the_environment():
    source = oidc_token_source({OIDC_TOKEN_ENV: ENV_TOKEN})

    with request_oidc_token(None):
        assert source() == ENV_TOKEN


def test_no_token_anywhere_reads_as_none():
    assert oidc_token_source({})() is None


def test_blank_tokens_count_as_missing():
    source = oidc_token_source({OIDC_TOKEN_ENV: "  \n"})

    with request_oidc_token("   "):
        assert source() is None


def test_tokens_are_trimmed():
    assert oidc_token_source({OIDC_TOKEN_ENV: f" {ENV_TOKEN}\n"})() == ENV_TOKEN


def test_the_environment_is_read_on_every_call():
    env: dict[str, str] = {}
    source = oidc_token_source(env)
    assert source() is None

    env[OIDC_TOKEN_ENV] = ENV_TOKEN

    assert source() == ENV_TOKEN


def test_the_default_environment_is_the_process_one(monkeypatch):
    monkeypatch.setenv(OIDC_TOKEN_ENV, ENV_TOKEN)

    assert oidc_token_source()() == ENV_TOKEN


def test_the_header_is_found_whatever_its_case():
    assert token_from_headers({"X-Vercel-OIDC-Token": REQUEST_TOKEN}) == REQUEST_TOKEN
    assert token_from_headers({"x-vercel-oidc-token": REQUEST_TOKEN}) == REQUEST_TOKEN
    assert token_from_headers({"authorization": "Bearer x"}) is None


def test_concurrent_requests_each_see_their_own_token():
    source = oidc_token_source({})

    async def one_request(token: str) -> str | None:
        with request_oidc_token(token):
            await asyncio.sleep(0)
            return source()

    async def both() -> list[str | None]:
        return list(await asyncio.gather(one_request("a"), one_request("b")))

    assert asyncio.run(both()) == ["a", "b"]
