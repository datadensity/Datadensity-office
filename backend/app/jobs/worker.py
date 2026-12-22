"""Runs queued jobs through their handlers.

A handler is `async def handle(job: ClaimedJob) -> None`. To fail it raises
`JobError(message, retryable=...)`; any other exception counts as retryable
(and is logged with its traceback). Retries back off exponentially (queue.py).
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from app.jobs.queue import ClaimedJob, JobQueue

logger = logging.getLogger(__name__)

Handler = Callable[[ClaimedJob], Awaitable[None]]

# Longer than the slowest handler run (an AI read of a large PDF, with retries).
DEFAULT_LEASE = timedelta(minutes=20)


class JobError(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class JobWorker:
    def __init__(
        self,
        queue: JobQueue,
        handlers: dict[str, Handler],
        *,
        poll_seconds: float = 2.0,
        concurrency: int = 2,
        lease: timedelta = DEFAULT_LEASE,
    ) -> None:
        self._queue = queue
        self._handlers = handlers
        self._poll = poll_seconds
        self._slots = asyncio.Semaphore(concurrency)
        self._lease = lease
        self._wake = asyncio.Event()
        self._running: set[asyncio.Task[None]] = set()
        queue.on_enqueue(self._wake.set)

    async def run_once(self) -> bool:
        """Claim and run one job to completion. False if nothing was due."""
        job = await self._queue.claim(lease=self._lease)
        if job is None:
            return False
        await self._execute(job)
        return True

    async def run(self, stop: asyncio.Event) -> None:
        logger.info("job worker started", extra={"kinds": sorted(self._handlers)})
        while not stop.is_set():
            await self._slots.acquire()
            # Cleared before looking, so an enqueue during the claim still wakes us.
            self._wake.clear()
            try:
                job = await self._queue.claim(lease=self._lease)
            except Exception:
                self._slots.release()
                logger.exception("could not claim a job")
                await self._sleep(stop)
                continue
            if job is None:
                self._slots.release()
                await self._sleep(stop)
                continue
            task = asyncio.create_task(self._run_and_release(job))
            self._running.add(task)
            task.add_done_callback(self._running.discard)
        # Let jobs in flight finish; an unfinished job's lease expires and it reruns.
        if self._running:
            await asyncio.wait(self._running, timeout=30)
        logger.info("job worker stopped")

    async def _sleep(self, stop: asyncio.Event) -> None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self._poll):
                stop_wait = asyncio.create_task(stop.wait())
                wake_wait = asyncio.create_task(self._wake.wait())
                try:
                    await asyncio.wait({stop_wait, wake_wait}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    stop_wait.cancel()
                    wake_wait.cancel()

    async def _run_and_release(self, job: ClaimedJob) -> None:
        try:
            await self._execute(job)
        finally:
            self._slots.release()

    async def _execute(self, job: ClaimedJob) -> None:
        handler = self._handlers.get(job.kind)
        log = {"job_id": str(job.id), "kind": job.kind, "attempt": job.attempts}
        if handler is None:
            await self._queue.fail(job, f"No handler for job kind {job.kind!r}", retryable=False)
            logger.error("unknown job kind", extra=log)
            return
        try:
            await handler(job)
        except JobError as exc:
            again = await self._queue.fail(job, exc.message, retryable=exc.retryable)
            # A retry is routine; giving up is an error (and reaches error monitoring).
            level = logging.WARNING if again else logging.ERROR
            logger.log(level, "job failed: %s", exc.message, extra={**log, "will_retry": again})
            return
        except Exception as exc:
            again = await self._queue.fail(job, f"Unexpected error: {exc}", retryable=True)
            logger.exception("job crashed", extra={**log, "will_retry": again})
            return
        await self._queue.succeed(job)
        logger.info("job done", extra=log)
