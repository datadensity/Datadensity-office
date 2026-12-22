"""Invoice numbers: INV-00001, INV-00002, … per organisation.

The next number is one more than the highest INV-n already used, so numbers a
person typed by hand (e.g. "2026/17") never collide with or reset the sequence.
Allocation happens under the organisation's write lock.
"""

import re
from collections.abc import Iterable

PREFIX = "INV-"
_SEQUENCE = re.compile(rf"^{PREFIX}(\d+)$", re.IGNORECASE)


def next_invoice_number(existing: Iterable[str]) -> str:
    highest = max(
        (int(m.group(1)) for n in existing if (m := _SEQUENCE.match(n.strip()))), default=0
    )
    return f"{PREFIX}{highest + 1:05d}"


def same_number(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()
