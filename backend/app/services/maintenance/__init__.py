"""Keeping Datadensity office healthy (plan §11, reliability).

- monitor.py       background jobs: counts, failures, retry
- housekeeping.py  old sessions, finished jobs and idempotency keys removed
- backups.py       spreadsheet copies in the organisation's Drive, and restore
- integrity.py     scheduled integrity checks (rows and cross-record), latest kept
- scheduler.py     the jobs and the poller that runs all of the above
"""
