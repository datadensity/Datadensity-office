"""Request parameters shared by several routes."""

from typing import Annotated

from fastapi import Header, Query

# A client-chosen key per intended create (e.g. one per form submission): repeating
# the request with the same key returns the first result instead of a duplicate.
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)]

AllowDuplicate = Annotated[
    bool, Query(description="Save even if it looks like an existing record.")
]
