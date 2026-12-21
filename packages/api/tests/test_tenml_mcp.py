"""Exercise the 10ML MCP adapter against recorded and hand-written replies."""

import asyncio
import json
import logging
from pathlib import Path

import httpx
import pytest
from coolhunter_api.application.ports import FragranceDiscovery
from coolhunter_api.domain.fragrance import FragranceRef
from coolhunter_api.infrastructure.tenml_mcp import DEFAULT_URL, TenMLDiscovery
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)

URL = "https://mcp.test/mcp"
FIXTURES = Path(__file__).parent / "fixtures" / "tenml_mcp"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def reply(name_or_body, **headers) -> httpx.Response:
    body = fixture(name_or_body) if isinstance(name_or_body, str) else name_or_body
    return httpx.Response(
        200,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "structuredContent": body,
                "content": [{"type": "text", "text": json.dumps(body)}],
            },
        },
        headers=headers,
    )


def tool_error(name: str) -> httpx.Response:
    return httpx.Response(
        200, json={"jsonrpc": "2.0", "id": 1, "result": fixture(name)}
    )


class Wire:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def call(self, index=0) -> tuple[str, dict]:
        params = json.loads(self.requests[index].content)["params"]
        return params["name"], params["arguments"]


class Time:
    def __init__(self):
        self.value = 100.0
        self.waits: list[float] = []

    def now(self):
        return self.value

    async def pause(self, seconds):
        self.waits.append(seconds)
        self.value += seconds
        await asyncio.sleep(0)


@pytest.fixture
def clock():
    return Time()


def run(wire, operation, clock=None):
    clock = clock or Time()

    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
            adapter = TenMLDiscovery(client, URL, clock=clock.now, sleep=clock.pause)
            return await operation(adapter)

    return asyncio.run(call())


def test_adapter_implements_the_port_and_defaults_to_the_public_endpoint():
    assert DEFAULT_URL == "https://mcp.10ml.com/mcp"
    adapter = TenMLDiscovery(httpx.AsyncClient())
    assert isinstance(adapter, FragranceDiscovery)


def test_each_call_is_one_stateless_json_rpc_post():
    wire = Wire(reply("search_described"))
    run(wire, lambda a: a.search(query="citrus"))
    request = wire.requests[0]
    assert request.method == "POST"
    assert str(request.url) == URL
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept"] == "application/json, text/event-stream"
    body = json.loads(request.content)
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "tools/call"
    assert "mcp-session-id" not in request.headers


def test_recommend_request_omits_empty_arguments_and_asks_for_detail():
    wire = Wire(reply("recommend_notes"))
    run(
        wire,
        lambda a: a.recommend(
            liked_notes=["vanilla", " ", "amber"],
            avoided_notes=["patchouli"],
            occasion="evening",
            gender=None,
            family=None,
            limit=5,
        ),
    )
    assert wire.call() == (
        "recommend_perfumes",
        {
            "liked_notes": ["vanilla", "amber"],
            "avoided_notes": ["patchouli"],
            "occasion": "evening",
            "limit": 5,
            "response_format": "detailed",
        },
    )


def test_recommend_with_no_input_sends_only_limit_and_format():
    wire = Wire(reply("recommend_empty"))
    page = run(wire, lambda a: a.recommend())
    assert wire.call() == (
        "recommend_perfumes",
        {"limit": 6, "response_format": "detailed"},
    )
    assert len(page.items) == 2


@pytest.mark.parametrize(
    ("asked", "sent"),
    [
        (50, (15, 15, 15, 10)),
        (15, (15, 15, 15, 10)),
        (0, (1, 1, 1, 1)),
        (-3, (1, 1, 1, 1)),
    ],
)
def test_limit_is_clamped_to_each_tools_own_maximum(asked, sent):
    wire = Wire(
        reply("recommend_notes"),
        reply("search_described"),
        reply("similar"),
        reply("alternatives"),
    )

    async def call(a):
        await a.recommend(limit=asked)
        await a.search(limit=asked)
        await a.similar("maison-francis-kurkdjian-baccarat-rouge-540-edp", limit=asked)
        await a.alternatives("creed-aventus-edp", limit=asked)

    run(wire, call)
    assert tuple(wire.call(i)[1]["limit"] for i in range(4)) == sent


def test_recommend_parses_picks_into_profiles_and_the_next_cursor():
    page = run(Wire(reply("recommend_notes")), lambda a: a.recommend(limit=2))
    assert page.total == 4286
    assert page.next_cursor == "bzU"
    first = page.items[0]
    assert first.id == "burberry-burberry-her-parfum-parfum"
    assert first.house == "Burberry"
    assert first.concentration == "Parfum"
    assert first.audience == "women"
    assert first.accords == ("fruity", "gourmand", "amber", "vanilla", "sweet")
    assert first.key_notes == ("amber", "vanilla", "cherry")
    assert first.pyramid.top == ("cherry",)
    assert first.pyramid.base == ("vanilla",)
    assert first.seasons == ("autumn", "winter")
    assert first.occasions == ("evening", "date night")
    assert first.styles == ("fruity", "gourmand", "sweet")
    assert first.other_versions is not None
    assert first.source_url == "https://10ml.com/search"
    assert first.projection is None and first.longevity is None


def test_cursor_is_forwarded_and_a_last_page_has_none():
    wire = Wire(reply({"total": 1, "picks": []}))
    page = run(wire, lambda a: a.recommend(cursor="bzU"))
    assert wire.call()[1]["cursor"] == "bzU"
    assert page.items == () and page.next_cursor is None and page.total == 1


def test_search_request_and_results():
    wire = Wire(reply("search_structured"))
    page = run(
        wire,
        lambda a: a.search(
            query="oud",
            house="Xerjoff",
            notes_include=["vanilla"],
            notes_exclude=["patchouli"],
            accords=["woody"],
            season="winter",
            limit=2,
        ),
    )
    assert wire.call() == (
        "search_perfumes",
        {
            "query": "oud",
            "house": "Xerjoff",
            "notes_include": ["vanilla"],
            "notes_exclude": ["patchouli"],
            "accords": ["woody"],
            "season": "winter",
            "limit": 2,
            "response_format": "detailed",
        },
    )
    assert page.items[0].id == "xerjoff-alexandria-ii-edp"
    assert page.items[0].year == 2012
    assert page.items[0].audience == "unisex"


def test_similar_uses_the_provider_id_and_omits_false_flags():
    wire = Wire(reply("similar"), reply("similar"))

    async def call(a):
        first = await a.similar("maison-francis-kurkdjian-baccarat-rouge-540-edp")
        await a.similar(
            "maison-francis-kurkdjian-baccarat-rouge-540-edp",
            steer="fresher",
            gender="unisex",
            other_houses_only=True,
        )
        return first

    page = run(wire, call)
    assert wire.call(0) == (
        "find_similar_perfumes",
        {
            "perfume": "maison-francis-kurkdjian-baccarat-rouge-540-edp",
            "limit": 6,
            "response_format": "detailed",
        },
    )
    assert wire.call(1)[1]["steer"] == "fresher"
    assert wire.call(1)[1]["other_houses_only"] is True
    assert page.items[0].id == "armaf-club-de-nuit-untold"
    assert page.next_cursor == "bzU"


def test_similar_for_another_target_returns_nothing():
    body = fixture("similar")
    body["target"]["id"] = "someone-else"
    page = run(Wire(reply(body)), lambda a: a.similar("asked-for-id"))
    assert page.items == ()


def test_alternatives_request_has_no_response_format_and_parses():
    wire = Wire(reply("alternatives"))
    found = run(
        wire, lambda a: a.alternatives("creed-aventus-edp", closeness="very close")
    )
    assert wire.call() == (
        "find_perfume_alternatives",
        {"perfume": "creed-aventus-edp", "closeness": "very close", "limit": 5},
    )
    assert [(x.profile_id, x.name, x.house, x.closeness) for x in found] == [
        (
            "al-haramain-laventure",
            "Al Haramain L'Aventure",
            "Al Haramain",
            "very close",
        ),
        ("zara-vibrant-leather", "Zara Vibrant Leather", "Zara", "same spirit"),
    ]
    assert found[0].why.startswith("Fruity-smoky")


def test_compare_request_and_result():
    ids = ["dior-sauvage-edp", "creed-aventus-edp"]
    wire = Wire(reply("compare"))
    result = run(wire, lambda a: a.compare(ids))
    assert wire.call() == (
        "compare_perfumes",
        {"perfumes": ids, "response_format": "detailed"},
    )
    assert [p.id for p in result.perfumes] == ids
    assert result.shared_notes == ("bergamot", "patchouli", "vanilla")
    assert result.unique_notes == {
        "dior-sauvage-edp": ("sichuan pepper", "lavender", "star anise"),
        "creed-aventus-edp": ("pineapple", "apple", "black currant"),
    }
    assert result.shared_accords == ("fresh", "woody")
    assert len(result.differences) == 3
    assert result.closeness == "different"
    assert all("?" not in (p.source_url or "") for p in result.perfumes)


@pytest.mark.parametrize("count", [0, 1, 5])
def test_compare_takes_two_to_four_ids(count):
    wire = Wire()
    with pytest.raises(ValueError):
        run(wire, lambda a: a.compare([f"id-{i}" for i in range(count)]))
    assert wire.requests == []


def test_a_reply_without_projection_pyramid_or_links_parses():
    page = run(Wire(reply("bare_profile")), lambda a: a.search())
    (item,) = page.items
    assert item.id == "acme-plain-edp"
    for unknown in (
        item.projection,
        item.longevity,
        item.pyramid,
        item.accords,
        item.key_notes,
        item.seasons,
        item.occasions,
        item.styles,
        item.other_versions,
        item.source_url,
        item.year,
        item.audience,
        item.concentration,
    ):
        assert unknown is None


@pytest.mark.parametrize("value", [0, 6, 4.5, "4", True, None])
def test_projection_and_longevity_keep_only_integers_one_to_five(value):
    body = {
        "results": [
            {
                "id": "x",
                "name": "X",
                "house": "H",
                "projection": value,
                "longevity": value,
            }
        ]
    }
    (item,) = run(Wire(reply(body)), lambda a: a.search()).items
    assert item.projection is None and item.longevity is None


def test_projection_and_longevity_are_kept_when_valid():
    body = {
        "results": [
            {"id": "x", "name": "X", "house": "H", "projection": 1, "longevity": 5}
        ]
    }
    (item,) = run(Wire(reply(body)), lambda a: a.search()).items
    assert (item.projection, item.longevity) == (1, 5)


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        (
            [{"type": "try", "url": "https://10ml.com/search?q=A&utm_source=mcp#frag"}],
            "https://10ml.com/search?q=A",
        ),
        (
            [
                {
                    "type": "try",
                    "url": "https://10ml.com/search?utm_source=mcp&utm_medium=x",
                }
            ],
            "https://10ml.com/search",
        ),
        (
            [{"type": "try", "url": "https://www.10ml.com/search?q=A"}],
            None,
        ),
        (
            [{"type": "guide", "url": "https://10ml.com/guides/x"}],
            None,
        ),
        ([{"type": "try", "url": "https://evil.test/search?q=A"}], None),
        ([{"type": "try", "url": "https://10ml.com.evil.test/x"}], None),
        ([{"type": "try", "url": "http://10ml.com/x"}], None),
        ("not a list", None),
    ],
)
def test_source_url_keeps_q_and_drops_utm_parameters(links, expected):
    body = {"results": [{"id": "x", "name": "X", "house": "H", "links": links}]}
    (item,) = run(Wire(reply(body)), lambda a: a.search()).items
    assert item.source_url == expected


def test_unknown_gender_stays_unknown():
    body = {"results": [{"id": "x", "name": "X", "house": "H", "gender": "other"}]}
    (item,) = run(Wire(reply(body)), lambda a: a.search()).items
    assert item.audience is None


# --- get ---------------------------------------------------------------------


def get_found(**changes):
    body = fixture("get_found")
    body["perfume"].update(changes)
    return reply(body)


def test_get_a_bare_name_resolved_to_one_concentration_is_assumed():
    wire = Wire(get_found())
    lookup = run(wire, lambda a: a.get(FragranceRef(name="Sauvage", house="Dior")))
    assert wire.call() == (
        "get_perfume",
        {"perfume": "Sauvage", "house": "Dior", "response_format": "detailed"},
    )
    assert lookup.status == "assumed_concentration"
    assert lookup.profile.id == "dior-sauvage-edp"


def test_get_a_bare_name_with_no_other_versions_is_found():
    lookup = run(
        Wire(get_found(other_versions=[])),
        lambda a: a.get(FragranceRef(name="Sauvage")),
    )
    assert lookup.status == "found"
    assert lookup.profile.id == "dior-sauvage-edp"


def test_get_a_bare_name_whose_profile_has_no_concentration_is_found():
    wire = Wire(get_found(concentration=None, name="Sauvage"))
    lookup = run(wire, lambda a: a.get(FragranceRef(name="Sauvage")))
    assert lookup.status == "found"


def test_get_a_flanker_is_not_the_bare_name():
    wire = Wire(get_found(name="Sauvage Elixir", id="dior-sauvage-elixir"))
    lookup = run(wire, lambda a: a.get(FragranceRef(name="Sauvage")))
    assert lookup.status == "not_found" and lookup.profile is None


def test_get_a_named_concentration_the_provider_matched_is_found():
    wire = Wire(get_found())
    lookup = run(
        wire,
        lambda a: a.get(
            FragranceRef(name="Sauvage", house="Dior", concentration="EDP")
        ),
    )
    assert lookup.status == "found"
    assert lookup.profile.id == "dior-sauvage-edp"
    assert wire.call()[1]["perfume"] == "Sauvage Eau de parfum"


def test_get_an_edt_asked_and_the_edp_answered_is_another_version():
    wire = Wire(get_found())
    lookup = run(
        wire,
        lambda a: a.get(
            FragranceRef(name="Sauvage", house="Dior", concentration="EDT")
        ),
    )
    # a candidate to offer, never the answer
    assert lookup.status == "other_version"
    assert lookup.profile.id == "dior-sauvage-edp"


def test_get_a_concentration_in_the_name_is_checked_too():
    wire = Wire(get_found())
    lookup = run(wire, lambda a: a.get(FragranceRef(name="Sauvage Eau de Toilette")))
    assert lookup.status == "other_version"
    assert lookup.profile.id == "dior-sauvage-edp"
    assert wire.call()[1]["perfume"] == "Sauvage Eau de Toilette"


def test_get_by_provider_id_sends_the_id_and_requires_the_same_id():
    wire = Wire(get_found(), get_found())

    async def call(a):
        ok = await a.get(
            FragranceRef(name="Sauvage", house="Dior", provider_id="dior-sauvage-edp")
        )
        other = await a.get(
            FragranceRef(name="Sauvage", provider_id="dior-sauvage-edt")
        )
        return ok, other

    ok, other = run(wire, call)
    assert wire.call(0)[1]["perfume"] == "dior-sauvage-edp"
    assert "house" not in wire.call(0)[1]
    assert ok.status == "found"
    assert other.status == "not_found" and other.profile is None


def test_get_found_false_is_not_found_and_never_shows_suggestions():
    lookup = run(
        Wire(reply("get_unknown")), lambda a: a.get(FragranceRef(name="Zzzz Qqq"))
    )
    assert lookup.status == "not_found"
    assert lookup.profile is None
    assert "suggestions" not in type(lookup).model_fields
    assert "not-a-perfume" not in lookup.model_dump_json().casefold().replace(" ", "-")


def test_get_by_a_house_the_index_does_not_cover_raises_not_in_index():
    with pytest.raises(FragranceNotInIndex):
        run(
            Wire(tool_error("error_not_covered")),
            lambda a: a.get(FragranceRef(name="Bleu de Chanel", house="Chanel")),
        )


# --- errors ------------------------------------------------------------------


def test_not_covered_sentence_is_not_in_index_not_an_outage():
    wire = Wire(tool_error("error_not_covered"))
    with pytest.raises(FragranceNotInIndex):
        run(wire, lambda a: a.recommend(likes=["Bleu de Chanel"]))
    assert len(wire.requests) == 1


def test_a_validation_sentence_is_a_rejected_query_not_an_outage():
    wire = Wire(tool_error("error_validation"))
    with pytest.raises(FragranceQueryRejected) as raised:
        run(wire, lambda a: a.search(query="x"))
    assert not isinstance(raised.value, FragranceCatalogUnavailable)
    assert raised.value.detail == ""
    assert len(wire.requests) == 1


@pytest.mark.parametrize("name", ["error_text"])
def test_any_other_tool_error_is_unavailable_and_is_not_retried(name):
    wire = Wire(tool_error(name))
    with pytest.raises(FragranceCatalogUnavailable) as raised:
        run(wire, lambda a: a.search(query="x"))
    assert not isinstance(raised.value, FragranceNotInIndex)
    assert raised.value.detail == ""
    assert len(wire.requests) == 1


def test_tool_error_is_read_from_the_body_even_when_the_status_is_not_200():
    response = httpx.Response(
        400, json={"jsonrpc": "2.0", "id": 1, "result": fixture("error_not_covered")}
    )
    with pytest.raises(FragranceNotInIndex):
        run(Wire(response), lambda a: a.search(query="x"))


def test_a_json_rpc_error_is_unavailable():
    response = httpx.Response(
        200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "x"}}
    )
    with pytest.raises(FragranceCatalogUnavailable):
        run(Wire(response), lambda a: a.search(query="x"))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="oops"),
        httpx.Response(200, json=[1]),
        httpx.Response(200, json={"result": {"content": []}}),
        httpx.Response(404, text="nope"),
        httpx.Response(200, json={"result": {"structuredContent": {"results": 3}}}),
        httpx.Response(
            200, json={"result": {"structuredContent": {"results": [{"id": "x"}]}}}
        ),
    ],
)
def test_malformed_or_permanent_failures_are_unavailable_without_retry(response):
    wire = Wire(response)
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda a: a.search())
    assert len(wire.requests) == 1


def test_structured_content_falls_back_to_the_text_json():
    body = fixture("search_described")
    response = httpx.Response(
        200,
        json={"result": {"content": [{"type": "text", "text": json.dumps(body)}]}},
    )
    page = run(Wire(response), lambda a: a.search())
    assert len(page.items) == 2


def test_event_stream_body_with_one_data_line_parses():
    text = (FIXTURES / "event_stream.sse").read_text()
    response = httpx.Response(
        200, text=text, headers={"Content-Type": "text/event-stream"}
    )
    lookup = run(
        Wire(response),
        lambda a: a.get(FragranceRef(name="Sauvage", provider_id="dior-sauvage-edp")),
    )
    assert lookup.status == "found"
    assert lookup.profile.id == "dior-sauvage-edp"


# --- reliability -------------------------------------------------------------


def test_transient_status_is_retried_then_succeeds(clock):
    wire = Wire(httpx.Response(503), reply("search_described"))
    page = run(wire, lambda a: a.search(), clock)
    assert len(page.items) == 2
    assert len(wire.requests) == 2
    assert 0.5 <= clock.waits[0] <= 2


@pytest.mark.parametrize("status", [408, 500, 502, 504, 520, 524])
def test_each_transient_status_is_retried(clock, status):
    wire = Wire(httpx.Response(status), reply("search_described"))
    run(wire, lambda a: a.search(), clock)
    assert len(wire.requests) == 2


def test_transport_error_is_retried(clock):
    wire = Wire(httpx.ConnectError("https://secret.test"), reply("search_described"))
    run(wire, lambda a: a.search(), clock)
    assert len(wire.requests) == 2


def test_exhausted_transient_failures_are_unavailable(clock):
    wire = Wire(*[httpx.Response(502) for _ in range(10)])
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda a: a.search(), clock)
    assert 2 <= len(wire.requests) <= 4
    assert sum(clock.waits) <= 8


def test_a_429_with_retry_after_pauses_then_succeeds(clock):
    wire = Wire(
        httpx.Response(429, headers={"Retry-After": "3"}), reply("search_described")
    )
    page = run(wire, lambda a: a.search(), clock)
    assert len(page.items) == 2
    assert sum(clock.waits) >= 3


def test_a_repeated_429_starts_the_cooldown_so_the_next_call_fails_fast(clock):
    wire = Wire(*[httpx.Response(429, headers={"Retry-After": "1"}) for _ in range(10)])

    async def call(a):
        with pytest.raises(FragranceCatalogUnavailable):
            await a.search(query="one")
        sent = len(wire.requests)
        waited = list(clock.waits)
        with pytest.raises(FragranceCatalogUnavailable):
            await a.search(query="two")
        assert len(wire.requests) == sent
        assert clock.waits == waited

    run(wire, call, clock)


def test_the_cooldown_ends(clock):
    wire = Wire(
        *[httpx.Response(429, headers={"Retry-After": "1"}) for _ in range(3)],
        reply("search_described"),
    )

    async def call(a):
        with pytest.raises(FragranceCatalogUnavailable):
            await a.search(query="one")
        clock.value += 600
        return await a.search(query="two")

    page = run(wire, call, clock)
    assert len(page.items) == 2


def test_a_retry_after_longer_than_the_deadline_does_not_wait(clock):
    wire = Wire(httpx.Response(429, headers={"Retry-After": "60"}))
    with pytest.raises(FragranceCatalogUnavailable):
        run(wire, lambda a: a.search(), clock)
    assert len(wire.requests) == 1
    assert clock.waits == []


def test_an_identical_call_within_five_minutes_hits_the_cache(clock):
    wire = Wire(reply("search_described"), reply("search_described"))

    async def call(a):
        first = await a.search(query="citrus", limit=5)
        clock.value += 299
        again = await a.search(limit=5, query="citrus")
        assert first == again
        clock.value += 2
        await a.search(query="citrus", limit=5)

    run(wire, call, clock)
    assert len(wire.requests) == 2


def test_different_arguments_or_tools_do_not_share_a_cache_entry():
    wire = Wire(
        reply("search_described"), reply("search_described"), reply("recommend_cold")
    )

    async def call(a):
        await a.search(query="citrus")
        await a.search(query="rose")
        await a.recommend(liked_notes=["rose"])

    run(wire, call)
    assert len(wire.requests) == 3


def test_errors_are_not_cached():
    wire = Wire(tool_error("error_not_covered"), reply("search_described"))

    async def call(a):
        with pytest.raises(FragranceNotInIndex):
            await a.search(query="x")
        await a.search(query="x")

    run(wire, call)
    assert len(wire.requests) == 2


def test_a_reply_that_fails_to_parse_is_not_cached():
    broken = {"perfumes": "not a list"}
    wire = Wire(reply(broken), reply("search_described"))

    async def call(a):
        with pytest.raises(FragranceCatalogUnavailable):
            await a.search(query="x")
        await a.search(query="x")

    run(wire, call)
    assert len(wire.requests) == 2


def test_the_cache_is_bounded(monkeypatch):
    from coolhunter_api.infrastructure import tenml_mcp

    monkeypatch.setattr(tenml_mcp, "_MAX_CACHE_ENTRIES", 2)
    wire = Wire(*[reply("search_described") for _ in range(4)])

    async def call(a):
        for query in ("a", "b", "c"):
            await a.search(query=query)
        await a.search(query="a")  # evicted, so a fourth request

    run(wire, call)
    assert len(wire.requests) == 4


def test_at_most_three_calls_are_in_flight():
    state = {"now": 0, "peak": 0, "total": 0}

    async def handler(request):
        state["now"] += 1
        state["total"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        return reply("search_described")

    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = TenMLDiscovery(client, URL)
            await asyncio.gather(*(adapter.search(query=f"q{i}") for i in range(8)))

    asyncio.run(call())
    assert state["total"] == 8
    assert state["peak"] == 3


def test_cancellation_stops_the_call():
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.sleep(10)

    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            task = asyncio.create_task(TenMLDiscovery(client, URL).search())
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(call())


# --- telemetry ---------------------------------------------------------------


@pytest.fixture(autouse=True)
def spans(monkeypatch):
    """A local Logfire instance: the global one stays unconfigured for other tests."""
    import logfire
    from coolhunter_api.infrastructure import tenml_mcp
    from logfire.testing import TestExporter
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    exporter = TestExporter()
    local = logfire.configure(
        local=True,
        send_to_logfire=False,
        console=False,
        additional_span_processors=[SimpleSpanProcessor(exporter)],
    )
    monkeypatch.setattr(tenml_mcp, "logfire", local)
    return exporter


def ours(exporter):
    return [
        {
            k: v
            for k, v in span["attributes"].items()
            if not k.startswith(("logfire.", "code."))
        }
        for span in exporter.exported_spans_as_dict()
        if span["name"].startswith("fragrance")
    ]


def test_spans_carry_only_tool_count_and_status(spans, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "zq-distinctive-query"
    wire = Wire(
        reply("search_described"),
        reply("get_found"),
        tool_error("error_not_covered"),
        tool_error("error_validation"),
        httpx.ConnectError(f"https://{secret}.test"),
        httpx.ConnectError(f"https://{secret}.test"),
        httpx.ConnectError(f"https://{secret}.test"),
        httpx.ConnectError(f"https://{secret}.test"),
    )

    async def call(a):
        await a.search(query=secret, house=secret, notes_include=[secret])
        await a.get(
            FragranceRef(name=secret, house="Dior", provider_id="dior-sauvage-edp")
        )
        with pytest.raises(FragranceNotInIndex):
            await a.similar(secret)
        with pytest.raises(FragranceQueryRejected):
            await a.alternatives(secret)
        with pytest.raises(FragranceCatalogUnavailable):
            await a.recommend(likes=[secret])

    run(wire, call)
    attributes = ours(spans)
    assert [a["tool"] for a in attributes] == [
        "search_perfumes",
        "get_perfume",
        "find_similar_perfumes",
        "find_perfume_alternatives",
        "recommend_perfumes",
    ]
    for a in attributes:
        assert set(a) <= {"tool", "count", "status"}
    assert attributes[0] == {"tool": "search_perfumes", "count": 2, "status": "ok"}
    assert attributes[1]["count"] == 1
    assert attributes[2]["status"] == "not_in_index"
    assert attributes[3]["status"] == "rejected"
    assert attributes[4]["status"] == "unavailable"
    rendered = json.dumps(spans.exported_spans_as_dict()) + caplog.text
    for leaked in (
        secret,
        "dior-sauvage-edp",
        "Sauvage",
        "Dior",
        "10ml.com",
        "vanilla",
    ):
        assert leaked not in rendered


# --- final-review guards -------------------------------------------------------


def test_recommend_takes_a_list_of_styles_and_search_a_single_style():
    wire = Wire(reply("recommend_notes"), reply("search_described"))

    async def call(a):
        await a.recommend(styles=["fresh", "clean"])
        await a.search(style="fresh")

    run(wire, call)
    assert wire.call(0)[1]["style"] == ["fresh", "clean"]
    assert wire.call(1)[1]["style"] == "fresh"


def test_compare_must_return_exactly_the_requested_fragrances():
    wire = Wire(reply("compare"))
    with pytest.raises(FragranceNotInIndex):
        run(wire, lambda a: a.compare(["dior-sauvage", "creed-aventus-edp"]))
    assert len(wire.requests) == 1


@pytest.mark.parametrize("bad", ["", "has space", "a/b", "x" * 121, "idé"])
def test_an_invalid_provider_id_is_rejected_before_any_request(bad):
    wire = Wire()

    async def call(a):
        for operation in (
            lambda: a.similar(bad),
            lambda: a.alternatives(bad),
            lambda: a.compare([bad, "creed-aventus-edp"]),
            lambda: a.get(FragranceRef(name="X", provider_id=bad)),
        ):
            with pytest.raises(FragranceQueryRejected):
                await operation()

    run(wire, call)
    assert wire.requests == []


@pytest.mark.parametrize(
    "operation",
    [
        lambda a: a.recommend(likes=["a"] * 7),
        lambda a: a.recommend(dislikes=["a"] * 7),
        lambda a: a.recommend(liked_notes=["a"] * 9),
        lambda a: a.recommend(avoided_notes=[f"n{i}" for i in range(9)]),
        lambda a: a.recommend(styles=["fresh", "clean", "dark", "green", "sweet"]),
        lambda a: a.recommend(likes=["a" * 121]),
        lambda a: a.recommend(cursor="c" * 65),
        lambda a: a.recommend(gender="robot"),
        lambda a: a.search(notes_exclude=["a"] * 9),
        lambda a: a.search(notes_include=["a" * 61]),
        lambda a: a.search(accords=["a"] * 7),
        lambda a: a.search(query="q" * 201),
        lambda a: a.search(house="h" * 81),
        lambda a: a.search(style="loud"),
        lambda a: a.similar("x", steer="louder"),
        lambda a: a.alternatives("x", closeness="twin"),
        lambda a: a.get(FragranceRef(name="n" * 121)),
    ],
)
def test_an_input_over_the_providers_limits_is_rejected_not_trimmed(operation):
    wire = Wire()
    with pytest.raises(FragranceQueryRejected):
        run(wire, operation)
    assert wire.requests == []


def test_inputs_at_the_providers_limits_are_sent_whole():
    wire = Wire(reply("recommend_notes"))
    run(
        wire,
        lambda a: a.recommend(
            likes=["a"] * 6,
            avoided_notes=[f"n{i}" for i in range(8)],
            styles=["fresh", "clean", "dark", "green"],
        ),
    )
    sent = wire.call()[1]
    assert len(sent["likes"]) == 6
    assert len(sent["avoided_notes"]) == 8
    assert len(sent["style"]) == 4


def test_recommend_reports_what_the_provider_recognised():
    body = {
        "picks": [],
        "taste": {
            "liked_perfumes": ["dior-sauvage-edp", {"id": "creed-aventus-edp"}],
            "liked_notes": ["vanilla"],
            "avoided_notes": ["patchouli"],
        },
    }
    page = run(Wire(reply(body)), lambda a: a.recommend(likes=["dior-sauvage-edp"]))
    assert page.recognised_likes == ("dior-sauvage-edp", "creed-aventus-edp")
    assert page.recognised_avoided_notes == ("patchouli",)
    assert page.generic is False and page.relaxed is False


def test_a_recommend_reply_that_recognised_nothing_is_generic():
    page = run(Wire(reply("recommend_empty")), lambda a: a.recommend())
    assert page.generic is True
    assert page.recognised_likes == () and page.recognised_avoided_notes == ()


def test_a_recommend_reply_with_recognised_notes_is_not_generic():
    page = run(Wire(reply("recommend_notes")), lambda a: a.recommend())
    assert page.generic is False
    assert page.recognised_avoided_notes == ("patchouli",)


def test_search_reports_relaxed_filters():
    body = fixture("search_described")
    body["relaxed"] = True
    relaxed = run(Wire(reply(body)), lambda a: a.search(query="x"))
    plain = run(Wire(reply("search_structured")), lambda a: a.search(query="y"))
    assert relaxed.relaxed is True
    assert plain.relaxed is False and plain.generic is False


def test_a_ref_needs_a_name_or_a_provider_id():
    assert FragranceRef(provider_id="dior-sauvage-edp").name is None
    with pytest.raises(ValueError):
        FragranceRef()
    with pytest.raises(ValueError):
        FragranceRef(name="  ")


def test_get_by_provider_id_alone():
    wire = Wire(get_found())
    lookup = run(wire, lambda a: a.get(FragranceRef(provider_id="dior-sauvage-edp")))
    assert lookup.status == "found"
    assert wire.call()[1]["perfume"] == "dior-sauvage-edp"


def test_a_flanker_is_not_another_version():
    wire = Wire(get_found(name="Sauvage Elixir", id="dior-sauvage-elixir"))
    lookup = run(
        wire, lambda a: a.get(FragranceRef(name="Sauvage", concentration="EDT"))
    )
    assert lookup.status == "not_found" and lookup.profile is None
