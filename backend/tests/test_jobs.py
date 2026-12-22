"""The background job queue and worker on the platform database."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.db.models import Job, JobStatus
from app.db.session import create_engine, create_session_factory
from app.jobs.queue import JobQueue, backoff
from app.jobs.worker import JobError, JobWorker
from tests.support import migrate

LEASE = timedelta(minutes=5)


@pytest.fixture
def queue_env(settings):
    """Runs `async def scenario(queue, sessions)` against a migrated database."""
    migrate(settings.database_url)

    def run(scenario):
        async def go():
            engine = create_engine(settings.database_url)
            sessions = create_session_factory(engine)
            try:
                return await scenario(JobQueue(sessions), sessions)
            finally:
                await engine.dispose()

        return asyncio.run(go())

    return run


async def job_row(sessions, job_id) -> Job:
    async with sessions() as db:
        return (await db.execute(select(Job).where(Job.id == job_id))).scalar_one()


def test_enqueue_dedupes_active_jobs_only(queue_env):
    async def scenario(queue, sessions):
        first = await queue.enqueue("k", {"a": 1}, dedupe_key="doc:1")
        assert await queue.enqueue("k", {"a": 1}, dedupe_key="doc:1") == first
        claimed = await queue.claim(lease=LEASE)
        assert claimed and claimed.id == first and claimed.payload == {"a": 1}
        assert await queue.enqueue("k", {}, dedupe_key="doc:1") == first  # still running
        await queue.succeed(claimed)
        assert await queue.enqueue("k", {}, dedupe_key="doc:1") != first  # done: new job

    queue_env(scenario)


def test_a_job_is_claimed_once(queue_env):
    async def scenario(queue, sessions):
        await queue.enqueue("k", {})
        a, b = await asyncio.gather(queue.claim(lease=LEASE), queue.claim(lease=LEASE))
        assert [a is None, b is None].count(True) == 1

    queue_env(scenario)


def test_concurrent_enqueues_of_one_key_make_one_job(queue_env):
    async def scenario(queue, sessions):
        ids = await asyncio.gather(*(queue.enqueue("k", {}, dedupe_key="msg:1") for _ in range(10)))
        async with sessions() as db:
            rows = (await db.execute(select(Job).where(Job.dedupe_key == "msg:1"))).all()
        return set(ids), len(rows)

    ids, rows = queue_env(scenario)
    assert len(ids) == 1 and rows == 1


def test_competing_workers_run_each_job_once(queue_env):
    runs: list[int] = []

    async def handler(job):
        await asyncio.sleep(0)  # let the other workers interleave
        runs.append(job.payload["n"])

    async def scenario(queue, sessions):
        for n in range(12):
            await queue.enqueue("k", {"n": n})
        workers = [JobWorker(queue, {"k": handler}) for _ in range(4)]

        async def drain(worker):
            while await worker.run_once():
                pass

        await asyncio.gather(*(drain(w) for w in workers))

    queue_env(scenario)
    assert sorted(runs) == list(range(12))


def test_retryable_failures_back_off_then_give_up(queue_env):
    async def scenario(queue, sessions):
        job_id = await queue.enqueue("k", {}, max_attempts=2)
        job = await queue.claim(lease=LEASE)
        assert await queue.fail(job, "busy", retryable=True) is True
        row = await job_row(sessions, job_id)
        assert row.status == JobStatus.QUEUED and row.last_error == "busy"
        assert await queue.claim(lease=LEASE) is None  # not due yet

        async with sessions() as db:  # time passes
            await db.execute(update(Job).values(run_after=row.created_at))
            await db.commit()
        job = await queue.claim(lease=LEASE)
        assert job and job.attempts == 2
        assert await queue.fail(job, "still busy", retryable=True) is False
        assert (await job_row(sessions, job_id)).status == JobStatus.FAILED

    queue_env(scenario)


def test_permanent_failures_are_not_retried(queue_env):
    async def scenario(queue, sessions):
        job_id = await queue.enqueue("k", {})
        assert await queue.fail(await queue.claim(lease=LEASE), "bad", retryable=False) is False
        assert (await job_row(sessions, job_id)).status == JobStatus.FAILED

    queue_env(scenario)


def test_an_expired_lease_is_claimed_again(queue_env):
    async def scenario(queue, sessions):
        job_id = await queue.enqueue("k", {}, max_attempts=2)
        assert await queue.claim(lease=timedelta(seconds=-1))  # its worker "died"
        again = await queue.claim(lease=timedelta(seconds=-1))
        assert again and again.id == job_id and again.attempts == 2
        # Died on the last attempt too: give up instead of looping forever.
        assert await queue.claim(lease=LEASE) is None
        row = await job_row(sessions, job_id)
        assert row.status == JobStatus.FAILED and "stopped" in (row.last_error or "")

    queue_env(scenario)


def test_backoff_grows_and_is_capped():
    assert [backoff(n).total_seconds() for n in (1, 2, 3)] == [5, 10, 20]
    assert backoff(30) == timedelta(minutes=5)


def test_worker_runs_handlers_and_records_outcomes(queue_env):
    seen = []

    async def ok(job):
        seen.append(job.payload["n"])

    async def broken(job):
        raise JobError("nope", retryable=False)

    async def crashes(job):
        raise RuntimeError("boom")

    async def scenario(queue, sessions):
        worker = JobWorker(queue, {"ok": ok, "broken": broken, "crashes": crashes})
        ids = [
            await queue.enqueue("ok", {"n": 1}),
            await queue.enqueue("broken", {}),
            await queue.enqueue("crashes", {}),
            await queue.enqueue("unknown", {}),
        ]
        while await worker.run_once():
            pass
        rows = [await job_row(sessions, i) for i in ids]
        return [(r.status, r.last_error) for r in rows]

    outcomes = queue_env(scenario)
    assert seen == [1]
    assert outcomes[0] == (JobStatus.SUCCEEDED, None)
    assert outcomes[1] == (JobStatus.FAILED, "nope")
    assert outcomes[2][0] == JobStatus.QUEUED and "boom" in outcomes[2][1]  # retried later
    assert outcomes[3][0] == JobStatus.FAILED


def test_worker_loop_wakes_on_enqueue_and_stops(queue_env):
    done = asyncio.Event

    async def scenario(queue, sessions):
        finished = done()

        async def handler(job):
            finished.set()

        worker = JobWorker(queue, {"k": handler}, poll_seconds=30)
        stop = asyncio.Event()
        loop = asyncio.create_task(worker.run(stop))
        await asyncio.sleep(0.05)
        await queue.enqueue("k", {})  # must not wait for the 30 s poll
        await asyncio.wait_for(finished.wait(), timeout=5)
        stop.set()
        await asyncio.wait_for(loop, timeout=5)

    queue_env(scenario)
