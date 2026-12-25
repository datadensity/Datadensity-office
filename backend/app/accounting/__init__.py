"""Accounting software integration, provider-neutral (plan §10).

`adapter.py` is the interface every provider implements (Xero first; Tally
later through a local connector). `mapping.py` turns Datadensity office records into
the documents an adapter posts. Both are pure: no I/O, no settings.
"""
