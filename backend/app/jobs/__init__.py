"""Background jobs (decisions.md D-023).

- queue.py   enqueue, claim (with a lease), succeed, fail-with-backoff
- worker.py  runs claimed jobs through registered handlers

Jobs live in the platform database, so they survive restarts and every API or
worker process sees the same queue. Run the worker inside the API process
(JOBS_IN_PROCESS=true, the default) or on its own with `python -m app.worker`.
"""
