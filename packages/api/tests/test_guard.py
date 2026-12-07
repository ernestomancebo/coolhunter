import asyncio

from coolhunter_api.entrypoints.guard import BodyGuard


def test_guard_ignores_non_http_scopes():

    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    asyncio.run(BodyGuard(inner, lambda scope: 1)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def _run(guard, scope=None):
    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = scope or {"type": "http", "headers": []}
    asyncio.run(guard(scope, receive, send))
    return sent


def test_error_after_the_response_started_sends_nothing_more(capsys):
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("secret-detail")

    sent = _run(BodyGuard(inner, lambda scope: 1))

    assert [m["type"] for m in sent] == ["http.response.start"]
    out = capsys.readouterr()
    assert "RuntimeError" in out.out + out.err
    assert "secret-detail" not in out.out + out.err


def test_a_failing_limit_lookup_is_a_500_problem_with_type_only_log(capsys):
    def broken(scope):
        raise RuntimeError("secret-detail")

    async def inner(scope, receive, send):
        raise AssertionError("must not run")

    sent = _run(BodyGuard(inner, broken))

    assert sent[0]["status"] == 500
    assert b'"internal-error"' in sent[1]["body"]
    assert b"secret-detail" not in sent[1]["body"]
    out = capsys.readouterr()
    assert "RuntimeError" in out.out + out.err
    assert "secret-detail" not in out.out + out.err
