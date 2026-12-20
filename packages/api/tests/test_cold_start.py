import pytest
from coolhunter_api.entrypoints import cold_start
from coolhunter_api.entrypoints.cold_start import (
    BOOT_EPOCH,
    boot_epoch,
    cold_start_attributes,
    instrument_cold_start,
    request_arrival,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

VERCEL_ID = "pdx1::gtgjw-1797804147040-7157a4809975"


def test_the_boot_epoch_is_the_number_the_cmd_wrote():
    assert boot_epoch({BOOT_EPOCH: "1797804152.250000000"}) == 1797804152.25


@pytest.mark.parametrize("environ", [{}, {BOOT_EPOCH: ""}, {BOOT_EPOCH: "soon"}])
def test_without_a_usable_boot_epoch_there_is_none(environ):
    assert boot_epoch(environ) is None


def test_the_arrival_is_the_millisecond_timestamp_in_the_vercel_id():
    assert request_arrival(VERCEL_ID) == 1797804147.04
    assert request_arrival("gjc8s-1797804053893-4ab095e2501b") == 1797804053.893


@pytest.mark.parametrize("header", [None, "", "no-timestamp-here", "a-123-b"])
def test_an_id_without_a_timestamp_has_no_arrival(header):
    assert request_arrival(header) is None


def test_the_attributes_split_the_wait_into_platform_imports_and_lifespan():
    found = cold_start_attributes(
        boot=105.0, imported=107.0, ready=107.25, arrival=100.0
    )

    assert found == {
        "cold_start.boot_to_imported_ms": 2000.0,
        "cold_start.imported_to_ready_ms": 250.0,
        "cold_start.boot_to_ready_ms": 2250.0,
        "cold_start.arrival_to_boot_ms": 5000.0,
        "cold_start.arrival_to_ready_ms": 7250.0,
    }


def test_without_an_arrival_only_the_process_numbers_are_left():
    found = cold_start_attributes(
        boot=105.0, imported=107.0, ready=107.25, arrival=None
    )

    assert set(found) == {
        "cold_start.boot_to_imported_ms",
        "cold_start.imported_to_ready_ms",
        "cold_start.boot_to_ready_ms",
    }


def test_a_clock_ahead_of_the_edge_shows_as_a_negative_platform_share():
    found = cold_start_attributes(boot=100.0, imported=101.0, ready=None, arrival=100.5)

    assert found["cold_start.arrival_to_boot_ms"] == -500.0
    assert "cold_start.boot_to_ready_ms" not in found


def served(environ, *, clock_values=(101.5, 101.75), emit=None, requests=()):
    """Run the app's lifespan and the given (path, headers) requests; return events."""
    events: list[tuple[str, dict]] = []
    app = FastAPI()

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/v1/profile")
    def profile():
        return {}

    times = iter(clock_values)
    instrument_cold_start(
        app,
        environ,
        clock=lambda: next(times),
        emit=emit or (lambda message, **kw: events.append((message, kw))),
    )
    with TestClient(app) as client:
        for path, headers in requests:
            assert client.get(path, headers=headers).status_code == 200
    return events


def test_the_first_real_request_sends_one_event_with_the_wait_split_up():
    events = served(
        {BOOT_EPOCH: "1797804152.0"},
        clock_values=(1797804153.5, 1797804153.75),
        requests=[("/v1/profile", {"x-vercel-id": VERCEL_ID})],
    )

    assert [message for message, _ in events] == ["cold start"]
    attributes = events[0][1]
    assert attributes["cold_start.boot_to_imported_ms"] == 1500.0
    assert attributes["cold_start.imported_to_ready_ms"] == 250.0
    assert attributes["cold_start.arrival_to_boot_ms"] == 4960.0
    assert attributes["vercel.request_id"] == VERCEL_ID


def test_an_id_without_a_timestamp_still_reports_the_process_numbers():
    events = served(
        {BOOT_EPOCH: "100.0"},
        requests=[("/v1/profile", {"x-vercel-id": "pdx1::abc-95000-def"})],
    )

    assert len(events) == 1
    assert "cold_start.arrival_to_boot_ms" not in events[0][1]


def test_a_request_without_the_header_still_reports_the_process_numbers():
    events = served({BOOT_EPOCH: "100.0"}, requests=[("/v1/profile", {})])

    assert len(events) == 1
    attributes = events[0][1]
    assert attributes["cold_start.boot_to_ready_ms"] == 1750.0
    assert "cold_start.arrival_to_boot_ms" not in attributes
    assert "vercel.request_id" not in attributes


def test_the_health_check_does_not_count_as_the_first_request():
    events = served(
        {BOOT_EPOCH: "100.0"},
        requests=[("/healthz", {}), ("/healthz", {}), ("/v1/profile", {})],
    )

    assert len(events) == 1


def test_only_the_first_request_reports():
    events = served(
        {BOOT_EPOCH: "100.0"},
        requests=[("/v1/profile", {}), ("/v1/profile", {}), ("/v1/profile", {})],
    )

    assert len(events) == 1


def test_a_run_outside_the_image_sends_nothing_and_adds_nothing():
    events = served({}, requests=[("/v1/profile", {})])

    assert events == []


def test_a_failing_emit_never_fails_the_request():
    def broken(message, **attributes):
        raise RuntimeError("logfire is down")

    served({BOOT_EPOCH: "100.0"}, emit=broken, requests=[("/v1/profile", {})])


def test_the_event_holds_no_path_and_no_user_data():
    events = served(
        {BOOT_EPOCH: "100.0"},
        requests=[
            (
                "/v1/profile",
                {"x-vercel-id": VERCEL_ID, "authorization": "Bearer secret-token"},
            )
        ],
    )

    text = repr(events)
    assert "secret-token" not in text
    assert "/v1/profile" not in text


def test_logfire_is_the_default_destination():
    import logfire

    assert cold_start.instrument_cold_start.__defaults__[-1] is logfire.info
