import json
import logging

import httpx
import pytest
import structlog.testing
from coolhunter_api.entrypoints import cli
from coolhunter_api.infrastructure.tenml_mcp import TenMLDiscovery

PHOTO = b"\x89PNG-not-really-a-png\x00\x01\x02"

BODY = {
    "people": [
        {
            "person": {"index": 0},
            "garments": [
                {
                    "class": "jeans",
                    "description": "blue straight jeans",
                    "matches": [{}, {}, {}, {}, {}],
                }
            ],
        }
    ],
    "unassigned": [],
}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("COOLHUNTER_API_URL", raising=False)


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "secret-name.png"
    path.write_bytes(PHOTO)
    return path


def install(monkeypatch, handler):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    def factory(timeout):
        return httpx.Client(transport=httpx.MockTransport(wrapped), timeout=timeout)

    monkeypatch.setattr(cli, "_client", factory)
    return seen


def ok(_request):
    return httpx.Response(200, json=BODY)


def test_match_posts_the_photo_and_prints_one_line_json(monkeypatch, photo, capsys):
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(photo)]) == 0
    out = capsys.readouterr().out
    assert json.loads(out) == BODY
    assert out.count("\n") == 1
    assert str(seen[0].url) == "http://127.0.0.1:8000/v1/match"
    assert seen[0].method == "POST"


def test_match_sends_the_file_bytes_unchanged(monkeypatch, photo):
    seen = install(monkeypatch, ok)
    cli.main(["match", str(photo)])
    body = seen[0].read()
    assert PHOTO in body
    assert b"secret-name" not in body
    assert b'name="photo"' in body


def test_pretty_indents(monkeypatch, photo, capsys):
    install(monkeypatch, ok)
    assert cli.main(["match", str(photo), "--pretty"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") > 5
    assert json.loads(out) == BODY


def test_summary_prints_one_line_per_garment_without_the_file_name(
    monkeypatch, photo, capsys
):
    install(monkeypatch, ok)
    assert cli.main(["match", str(photo), "--summary"]) == 0
    out = capsys.readouterr().out
    assert out == "person 0: jeans: blue straight jeans -> 5 matches\n"
    assert "secret-name" not in out


@pytest.mark.parametrize("status", [422, 500])
def test_problem_json_prints_the_slug_and_status(monkeypatch, photo, capsys, status):
    problem = {
        "type": "invalid-image",
        "title": "Invalid image",
        "status": status,
        "detail": "",
    }
    install(
        monkeypatch,
        lambda _r: httpx.Response(
            status, json=problem, headers={"content-type": "application/problem+json"}
        ),
    )
    assert cli.main(["match", str(photo)]) == 1
    captured = capsys.readouterr()
    assert captured.err == f"error: invalid-image ({status})\n"
    assert captured.out == ""


def test_non_problem_error_body_still_reports_the_status(monkeypatch, photo, capsys):
    install(monkeypatch, lambda _r: httpx.Response(502, text="<html>bad gateway"))
    assert cli.main(["match", str(photo)]) == 1
    assert capsys.readouterr().err == "error: invalid-response (502)\n"


def test_connection_error_exits_2_without_traceback_or_file_name(
    monkeypatch, photo, capsys
):
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    install(monkeypatch, boom)
    assert cli.main(["match", str(photo)]) == 2
    err = capsys.readouterr().err
    assert err == "error: cannot reach http://127.0.0.1:8000\n"
    assert "Traceback" not in err
    assert "secret-name" not in err


def test_missing_file_exits_2_without_the_file_name(monkeypatch, tmp_path, capsys):
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(tmp_path / "ghost-file.png")]) == 2
    err = capsys.readouterr().err
    assert err == "error: no such file\n"
    assert "ghost-file" not in err
    assert seen == []


def test_url_comes_from_the_environment_and_the_flag_overrides_it(monkeypatch, photo):
    seen = install(monkeypatch, ok)
    monkeypatch.setenv("COOLHUNTER_API_URL", "http://api.test:9000")
    cli.main(["match", str(photo)])
    cli.main(["match", str(photo), "--url", "http://other.test"])
    assert str(seen[0].url) == "http://api.test:9000/v1/match"
    assert str(seen[1].url) == "http://other.test/v1/match"


def test_timeout_defaults_to_300_and_is_configurable(monkeypatch, photo):
    timeouts = []

    def factory(timeout):
        timeouts.append(timeout)
        return httpx.Client(transport=httpx.MockTransport(ok), timeout=timeout)

    monkeypatch.setattr(cli, "_client", factory)
    cli.main(["match", str(photo)])
    cli.main(["match", str(photo), "--timeout", "5"])
    assert timeouts == [300, 5]


def test_match_reads_no_dotenv_and_no_other_variable(monkeypatch, photo, tmp_path):
    (tmp_path / ".env").write_text("COOLHUNTER_API_URL=http://dotenv.test\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COOLHUNTER_HOST", "not-an-address")
    monkeypatch.setenv("COOLHUNTER_PORT", "0")
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(photo)]) == 0
    assert str(seen[0].url) == "http://127.0.0.1:8000/v1/match"


@pytest.fixture
def run(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.append((a, k)))
    for name in ("COOLHUNTER_HOST", "COOLHUNTER_PORT"):
        monkeypatch.delenv(name, raising=False)
    return calls


@pytest.fixture
def no_logging_setup(monkeypatch):
    # serve configures the JSON stream; keep the captured processors in place here
    monkeypatch.setattr(cli, "configure_logging", lambda *args, **kwargs: None)


def test_serve_runs_uvicorn_on_the_configured_host_and_port(
    monkeypatch, run, no_logging_setup
):
    monkeypatch.setenv("COOLHUNTER_PORT", "9001")
    with structlog.testing.capture_logs() as logs:
        assert cli.main(["serve"]) == 0
    assert run == [
        (
            ("coolhunter_api.entrypoints.main:app",),
            {"host": "127.0.0.1", "port": 9001},
        )
    ]
    assert logs == []


def test_serve_warns_once_when_the_host_is_not_loopback(
    monkeypatch, run, no_logging_setup
):
    monkeypatch.setenv("COOLHUNTER_HOST", "0.0.0.0")
    with structlog.testing.capture_logs() as logs:
        assert cli.main(["serve"]) == 0
    assert run[0][1]["host"] == "0.0.0.0"
    warnings = [log for log in logs if log["log_level"] == "warning"]
    assert [log["event"] for log in warnings] == ["serving_on_non_loopback_host"]


def _problem(slug):
    return httpx.Response(
        400, json={"type": slug, "title": "t", "status": 400, "detail": ""}
    )


@pytest.mark.parametrize(
    "slug", ["Bad Slug!", "x" * 65, "", None, 7, "a/../b c", "UPPER"]
)
def test_unsafe_problem_slugs_become_http_error(monkeypatch, photo, capsys, slug):
    install(monkeypatch, lambda _r: _problem(slug))
    assert cli.main(["match", str(photo)]) == 1
    assert capsys.readouterr().err == "error: http-error (400)\n"


def test_a_url_shaped_slug_keeps_its_last_segment(monkeypatch, photo, capsys):
    install(monkeypatch, lambda _r: _problem("https://x.test/problems/not-a-fashion"))
    assert cli.main(["match", str(photo)]) == 1
    assert capsys.readouterr().err == "error: not-a-fashion (400)\n"


def test_non_json_200_is_an_invalid_response(monkeypatch, photo, capsys):
    install(monkeypatch, lambda _r: httpx.Response(200, text="<html>hi"))
    assert cli.main(["match", str(photo)]) == 1
    captured = capsys.readouterr()
    assert captured.err == "error: invalid-response (200)\n"
    assert captured.out == ""


def test_a_redirect_is_an_error(monkeypatch, photo, capsys):
    install(
        monkeypatch,
        lambda _r: httpx.Response(302, headers={"location": "http://elsewhere.test/"}),
    )
    assert cli.main(["match", str(photo)]) == 1
    captured = capsys.readouterr()
    assert captured.err == "error: invalid-response (302)\n"
    assert captured.out == ""


@pytest.mark.parametrize("flags", [[], ["--summary"]])
@pytest.mark.parametrize("payload", [[1, 2], {"people": [{}]}, {"people": 3}, "x"])
def test_unexpected_json_shapes_are_invalid_responses(
    monkeypatch, photo, capsys, flags, payload
):
    install(monkeypatch, lambda _r: httpx.Response(200, json=payload))
    code = cli.main(["match", str(photo), *flags])
    captured = capsys.readouterr()
    if flags or not isinstance(payload, dict):
        assert code == 1
        assert captured.err == "error: invalid-response (200)\n"
        assert captured.out == ""


@pytest.mark.parametrize("exc", [httpx.ReadTimeout("slow"), httpx.ReadError("reset")])
def test_transport_failures_exit_2_in_one_line(monkeypatch, photo, capsys, exc):
    def boom(request):
        raise exc

    install(monkeypatch, boom)
    assert cli.main(["match", str(photo)]) == 2
    err = capsys.readouterr().err
    assert err == "error: cannot reach http://127.0.0.1:8000\n"


def test_a_directory_cannot_be_read(monkeypatch, tmp_path, capsys):
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(tmp_path)]) == 2
    assert capsys.readouterr().err == "error: cannot read file\n"
    assert seen == []


def test_an_unreadable_file_cannot_be_read(monkeypatch, photo, capsys):
    photo.chmod(0)
    try:
        install(monkeypatch, ok)
        assert cli.main(["match", str(photo)]) == 2
        err = capsys.readouterr().err
    finally:
        photo.chmod(0o600)
    assert err == "error: cannot read file\n"
    assert "secret-name" not in err


def test_an_oversized_file_is_refused_before_reading_it(monkeypatch, tmp_path, capsys):
    big = tmp_path / "big.png"
    with big.open("wb") as handle:
        handle.truncate(10 * 1024 * 1024 + 1)
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(big)]) == 2
    assert capsys.readouterr().err == "error: file too large\n"
    assert seen == []


def test_a_file_of_exactly_the_limit_is_sent(monkeypatch, tmp_path):
    edge = tmp_path / "edge.png"
    with edge.open("wb") as handle:
        handle.truncate(10 * 1024 * 1024)
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(edge)]) == 0
    assert len(seen) == 1


@pytest.mark.parametrize("url", ["http://[bad", "http://exa mple.test"])
def test_an_invalid_url_exits_2_without_echoing_it(monkeypatch, photo, capsys, url):
    seen = install(monkeypatch, ok)
    assert cli.main(["match", str(photo), "--url", url]) == 2
    err = capsys.readouterr().err
    assert err == "error: invalid url\n"
    assert seen == []


def test_userinfo_is_never_echoed(monkeypatch, photo, capsys):
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    install(monkeypatch, boom)
    url = "http://alice:hunter2@api.test:9000"
    assert cli.main(["match", str(photo), "--url", url]) == 2
    err = capsys.readouterr().err
    assert err == "error: cannot reach http://api.test:9000\n"
    assert "alice" not in err and "hunter2" not in err


# --- smoke-catalog


@pytest.fixture(autouse=True)
def _no_global_logfire(monkeypatch):
    # a configured global Logfire would leak into other test modules; the catalog's
    # spans go to a local instance instead
    import logfire
    from coolhunter_api.infrastructure import shopify_catalog, tenml_mcp

    monkeypatch.setattr(cli, "_quiet_telemetry", lambda: None)
    local = logfire.configure(local=True, send_to_logfire=False, console=False)
    monkeypatch.setattr(shopify_catalog, "logfire", local)
    monkeypatch.setattr(tenml_mcp, "logfire", local)


def _catalog_wire(monkeypatch, products: int):
    from coolhunter_api.infrastructure import container

    seen = []

    def answer(request):
        body = json.loads(request.content)
        seen.append(body)
        if body["method"] == "tools/list":
            tools = [
                {
                    "name": name,
                    "inputSchema": {"properties": {"catalog": {}, "meta": {}}},
                }
                for name in ("search_catalog", "lookup_catalog")
            ]
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": 1, "result": {"tools": tools}}
            )
        count = products if body["params"]["name"] == "search_catalog" else 1
        items = [
            {
                "id": f"gid://shopify/p/test-{n}",
                "title": "Fake product title",
                "media": [],
                "variants": [],
            }
            for n in range(count)
        ]
        content = {"products": items, "pagination": {"has_next_page": False}}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": content}},
        )

    def client(timeout, closers):
        made = httpx.AsyncClient(transport=httpx.MockTransport(answer), timeout=timeout)
        closers.append(made.aclose)
        return made

    monkeypatch.setattr(container, "_http_client", client)
    return seen


def test_smoke_catalog_prints_counts_only(monkeypatch, clean_env, capsys):
    seen = _catalog_wire(monkeypatch, products=3)
    assert cli.main(["smoke-catalog"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == ["tools ok", "products 3", "lookup 1"]
    assert "Fake product" not in out
    assert [body["method"] for body in seen] == [
        "tools/list",
        "tools/call",
        "tools/call",
    ]
    assert seen[2]["params"]["arguments"]["catalog"]["ids"] == [
        "gid://shopify/p/test-0"
    ]


def test_smoke_catalog_reports_a_missing_tool(monkeypatch, clean_env, capsys):
    from coolhunter_api.infrastructure import container

    def answer(request):
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}
        )

    def client(timeout, closers):
        return httpx.AsyncClient(transport=httpx.MockTransport(answer))

    monkeypatch.setattr(container, "_http_client", client)
    assert cli.main(["smoke-catalog"]) == 1
    assert "search_catalog" in capsys.readouterr().err


# --- smoke-fragrance


def _fragrance_wire(monkeypatch):
    from coolhunter_api.infrastructure import container

    seen = []
    item = {"id": "secret-id-1", "house": "Secret House", "name": "Secret Name"}

    def answer(request):
        body = json.loads(request.content)
        seen.append(body["params"])
        tool, arguments = body["params"]["name"], body["params"]["arguments"]
        if tool == "get_perfume" and arguments["perfume"] != "secret-id-1":
            content = {"found": False, "suggestions": [item]}
        elif tool == "get_perfume":
            content = {"found": True, "perfume": {**item, "concentration": "EDP"}}
        elif tool == "recommend_perfumes":
            content = {"picks": [{"perfume": item}, {"perfume": item}]}
        else:
            content = {"results": [item], "total": 1}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": content}},
        )

    clients = []

    def client(timeout, closers):
        made = httpx.AsyncClient(transport=httpx.MockTransport(answer), timeout=timeout)
        closers.append(made.aclose)
        clients.append(made)
        return made

    monkeypatch.setattr(container, "_http_client", client)
    monkeypatch.setattr(cli, "_FRAGRANCE_PAUSE", 0)
    # the smoke command quiets the httpx logger: restore its level afterwards
    httpx_logger = logging.getLogger("httpx")
    monkeypatch.setattr(httpx_logger, "level", httpx_logger.level)
    return seen, clients


def test_smoke_fragrance_prints_counts_and_statuses_only(
    monkeypatch, clean_env, capsys
):
    seen, clients = _fragrance_wire(monkeypatch)
    assert cli.main(["smoke-fragrance"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "tools recommend search get get",
        "items 2",
        "search items 1",
        "get found",
        "unknown not_found",
    ]
    for private in ("Secret", "secret", "vanilla", "citrus", "Zzyzx", "http"):
        assert private not in out
    assert [call["name"] for call in seen] == [
        "recommend_perfumes",
        "search_perfumes",
        "get_perfume",
        "get_perfume",
    ]
    assert all(client.is_closed for client in clients)
    assert logging.getLogger("httpx").level == logging.WARNING


def test_smoke_fragrance_reports_an_outage_by_slug_only(monkeypatch, clean_env, capsys):
    from coolhunter_api.infrastructure import container

    def answer(request):
        return httpx.Response(500)

    def client(timeout, closers):
        return httpx.AsyncClient(transport=httpx.MockTransport(answer))

    async def no_sleep(seconds):
        return None

    def discovery(http, url):
        return TenMLDiscovery(http, url, sleep=no_sleep)

    monkeypatch.setattr(container, "_http_client", client)
    monkeypatch.setattr(container, "TenMLDiscovery", discovery)
    monkeypatch.setattr(cli, "_FRAGRANCE_PAUSE", 0)
    httpx_logger = logging.getLogger("httpx")
    monkeypatch.setattr(httpx_logger, "level", httpx_logger.level)
    assert cli.main(["smoke-fragrance"]) == 1
    assert capsys.readouterr().err == "error: fragrance-catalog-unavailable\n"
