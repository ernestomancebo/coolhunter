"""One heavy photo job at a time per process, to bound memory.

Selfie analyses and garment cuts share one PhotoLimit (wired in container.py).
"""

import asyncio
import contextvars
from collections.abc import Callable


class PhotoLimit:
    """Runs blocking jobs in a worker thread, one at a time.

    Callers queue on the event loop, holding no thread. The turn follows the
    job, not the caller: a cancelled caller's thread runs on, and the next job
    starts only when it has ended.
    """

    def __init__(self) -> None:
        self._turn = asyncio.Semaphore(1)

    async def run[*Ts, T](self, work: Callable[[*Ts], T], *args: *Ts) -> T:
        await self._turn.acquire()
        try:
            # an executor future, unlike a task, is done only when the thread is;
            # the context goes along as asyncio.to_thread would take it
            job = asyncio.get_running_loop().run_in_executor(
                None, contextvars.copy_context().run, work, *args
            )
        except BaseException:
            self._turn.release()
            raise
        job.add_done_callback(self._ended)
        # wait() leaves the job running when the caller is cancelled
        await asyncio.wait((job,))
        return job.result()

    def _ended(self, job: asyncio.Future) -> None:
        self._turn.release()
        if not job.cancelled():
            job.exception()  # seen: nobody is left to read it after a cancellation
