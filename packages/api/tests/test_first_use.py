import httpx
import pytest
import sqlalchemy
from coolhunter_api.infrastructure.clerk_auth import _HttpxJWKClient
from coolhunter_api.infrastructure.pg_stores import time_first_connect
from coolhunter_api.platform import first_use


@pytest.fixture(autouse=True)
def silent():
    first_use.disable()
    yield
    first_use.disable()


@pytest.fixture
def sent():
    events: list[tuple[str, dict]] = []
    first_use.enable(lambda message, **kw: events.append((message, kw)))
    return events


def test_nothing_is_sent_until_it_is_enabled():
    events: list[object] = []

    first_use.record("database connect", 0.5)
    first_use.enable(lambda *a, **kw: events.append(a))

    assert events == []
    first_use.record("database connect", 0.5)
    assert len(events) == 1  # the name was not used up by the silent call


def test_a_name_is_sent_once_with_its_duration_in_ms(sent):
    first_use.record("database connect", 0.4567)
    first_use.record("database connect", 9.0)
    first_use.record("clerk jwks", 0.12)

    assert sent == [
        ("first use", {"first_use.name": "database connect", "first_use.ms": 456.7}),
        ("first use", {"first_use.name": "clerk jwks", "first_use.ms": 120.0}),
    ]


def test_a_failing_sink_never_reaches_the_caller():
    def broken(message, **attributes):
        raise RuntimeError("logfire is down")

    first_use.enable(broken)

    first_use.record("database connect", 0.1)


def test_timed_records_the_block_even_when_it_raises(sent):
    with pytest.raises(ValueError), first_use.timed("clerk jwks"):
        raise ValueError("boom")

    assert [kw["first_use.name"] for _, kw in sent] == ["clerk jwks"]


def test_the_engines_first_connection_is_timed_and_later_ones_are_not(sent):
    engine = sqlalchemy.create_engine("sqlite://")
    time_first_connect(engine)

    with engine.connect():
        pass
    engine.dispose()  # the next connect opens a new connection
    with engine.connect():
        pass

    assert [kw["first_use.name"] for _, kw in sent] == ["database connect"]
    assert sent[0][1]["first_use.ms"] >= 0


def test_the_first_jwks_fetch_is_timed_and_names_no_url(sent):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "keys": [{"kty": "oct", "kid": "k1", "alg": "HS256", "k": "c2VjcmV0"}]
            },
        )
    )
    client = _HttpxJWKClient(
        "https://clerk.example.test/.well-known/jwks.json",
        http=httpx.Client(transport=transport),
    )

    client.fetch_data()
    client.fetch_data()

    assert [kw["first_use.name"] for _, kw in sent] == ["clerk jwks"]
    assert "clerk.example.test" not in repr(sent)
