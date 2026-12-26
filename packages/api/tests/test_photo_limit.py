"""One heavy photo job at a time per process, shared by selfies and garment cuts."""

import asyncio
import contextvars
import threading

import numpy as np
import pytest
from coolhunter_api.infrastructure.garment_cutout import OnnxGarmentCutter
from coolhunter_api.infrastructure.mediapipe_face import MediaPipeFaceAnalyser
from coolhunter_api.infrastructure.photo_limit import PhotoLimit


class Gate:
    """A job that stays in its thread until released, counting who is inside."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.started: list[str] = []
        self._lock = threading.Lock()
        self._running = self.most = 0

    def job(self, name: str) -> str:
        with self._lock:
            self.started.append(name)
            self._running += 1
            self.most = max(self.most, self._running)
        self.entered.set()
        self.release.wait(5)
        with self._lock:
            self._running -= 1
        return name


async def _settle() -> None:
    """Time for a queued job to start, if it wrongly can."""
    await asyncio.sleep(0.2)


def test_the_next_job_waits_and_the_event_loop_keeps_running():
    limit, gate = PhotoLimit(), Gate()

    async def run():
        jobs = [asyncio.create_task(limit.run(gate.job, n)) for n in "abcdefgh"]
        await _settle()
        # reached while a job sits in its thread: the loop is not blocked, and
        # the waiting jobs hold no worker thread
        assert gate.started == ["a"]
        assert await asyncio.wait_for(asyncio.to_thread(lambda: 1), 1) == 1
        gate.release.set()
        return await asyncio.gather(*jobs)

    assert asyncio.run(run()) == list("abcdefgh")
    assert gate.most == 1


def test_a_cancelled_caller_keeps_the_turn_until_its_thread_ends():
    limit, gate = PhotoLimit(), Gate()

    async def run():
        first = asyncio.create_task(limit.run(gate.job, "first"))
        assert await asyncio.to_thread(gate.entered.wait, 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(limit.run(gate.job, "second"))
        await _settle()
        assert gate.started == ["first"]
        gate.release.set()
        assert await asyncio.wait_for(second, 5) == "second"

    asyncio.run(run())
    assert gate.most == 1


def test_a_caller_cancelled_while_waiting_never_runs_and_frees_nothing():
    limit, gate = PhotoLimit(), Gate()

    async def run():
        first = asyncio.create_task(limit.run(gate.job, "first"))
        assert await asyncio.to_thread(gate.entered.wait, 5)
        waiting = asyncio.create_task(limit.run(gate.job, "waiting"))
        await asyncio.sleep(0)
        waiting.cancel()
        third = asyncio.create_task(limit.run(gate.job, "third"))
        await _settle()
        assert gate.started == ["first"]
        gate.release.set()
        await asyncio.wait_for(asyncio.gather(first, third), 5)

    asyncio.run(run())
    assert gate.started == ["first", "third"]


def test_a_failed_job_frees_the_turn_and_its_error_reaches_the_caller():
    limit = PhotoLimit()

    def fail():
        raise ValueError("boom")

    async def run():
        with pytest.raises(ValueError, match="boom"):
            await limit.run(fail)
        return await asyncio.wait_for(limit.run(lambda: "next"), 5)

    assert asyncio.run(run()) == "next"


def test_an_error_after_the_caller_left_frees_the_turn_without_a_loop_error():
    limit, gate = PhotoLimit(), Gate()
    reported = []

    def fail():
        gate.job("first")
        raise ValueError("boom")

    async def run():
        asyncio.get_running_loop().set_exception_handler(
            lambda _, context: reported.append(context["message"])
        )
        first = asyncio.create_task(limit.run(fail))
        assert await asyncio.to_thread(gate.entered.wait, 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        gate.release.set()
        assert await asyncio.wait_for(limit.run(lambda: "next"), 5) == "next"

    asyncio.run(run())
    assert reported == []


def test_the_job_sees_the_callers_context():
    limit = PhotoLimit()
    request = contextvars.ContextVar("request", default="none")

    async def run():
        request.set("r1")
        return await limit.run(request.get)

    assert asyncio.run(run()) == "r1"


def test_a_selfie_waits_while_a_garment_is_cut():
    limit, gate = PhotoLimit(), Gate()

    def mask(image):
        gate.job("cut")
        return np.ones(image.shape[:2], bool)

    cutter = OnnxGarmentCutter(None, None, mask, 1_000, limit=limit)
    analyser = MediaPipeFaceAnalyser(None, None, 1_000, limit=limit)
    cutter._cut = lambda photo, allow_print: mask(np.zeros((2, 2, 3)))
    analyser._analyse = lambda data: gate.job("selfie")

    async def run():
        cut = asyncio.create_task(cutter.cut(b"", allow_print=True))
        assert await asyncio.to_thread(gate.entered.wait, 5)
        selfie = asyncio.create_task(analyser.analyse(b""))
        await _settle()
        assert gate.started == ["cut"]
        gate.release.set()
        await asyncio.wait_for(asyncio.gather(cut, selfie), 5)

    asyncio.run(run())
    assert gate.started == ["cut", "selfie"]
