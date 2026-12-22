"""Standalone background worker.

    uv run python -m app.worker

Use it when JOBS_IN_PROCESS=false, to scale API and workers separately. With
several processes the per-organisation write lock must be shared, so run them
on Postgres (decisions.md D-012); SQLite is for a single process.
"""

import asyncio
import contextlib
import logging
import signal

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.observability import init_error_monitoring
from app.runtime import build_runtime

logger = logging.getLogger("app.worker")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    init_error_monitoring(settings)
    if settings.database_url.startswith("sqlite"):
        logger.warning("a separate worker on SQLite does not share write locks with the API")
    runtime = build_runtime(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # Not on Windows, where Ctrl+C raises KeyboardInterrupt instead.
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    tasks = [runtime.job_worker().run(stop)]
    tasks.extend(p.run(stop) for p in runtime.pollers())
    try:
        await asyncio.gather(*tasks)
    finally:
        await runtime.aclose()


if __name__ == "__main__":
    asyncio.run(main())
