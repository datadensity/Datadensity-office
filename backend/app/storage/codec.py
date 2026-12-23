"""Converting records to and from spreadsheet rows.

Every value is stored as text (decisions.md D-014): Decimal amounts keep their
exact digits, dates are ISO 8601, structured fields are compact JSON, and None
is an empty cell. `row_hash` fingerprints the row's non-empty data cells at write
time; a mismatch on read means someone edited the row by hand.
"""

import hashlib
import json
import types
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel
from pydantic_core import to_jsonable_python

from app.storage.schema import ROW_HASH, TabSchema, column_key

Cells = dict[str, str]


# --- A1 notation ----------------------------------------------------------------------


def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def quote_tab(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def header_keys(row: list[str]) -> list[str]:
    """A header row (labels or keys) as column keys."""
    return [column_key(h) if h else "" for h in row]


def tab_range(name: str) -> str:
    return quote_tab(name)


def row_range(name: str, row_number: int, width: int) -> str:
    return f"{quote_tab(name)}!A{row_number}:{column_letter(width - 1)}{row_number}"


# --- Values ---------------------------------------------------------------------------


def to_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal | UUID | int | str):
        return str(value)
    if isinstance(value, dict | list | tuple | BaseModel):
        # JSON mode all the way down: lists of models, dates, Decimals, UUIDs.
        data = to_jsonable_python(value, fallback=str)
        return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return str(value)


def row_hash(tab: TabSchema, cells: Cells) -> str:
    """Hash of the non-empty data cells, by column name.

    Keyed by name and skipping empty cells, so adding a column to the schema
    (always appended empty, D-015) leaves the hashes of existing rows valid.
    """
    filled = {c: cells[c] for c in tab.data_columns if cells.get(c, "") != ""}
    canonical = json.dumps(filled, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def encode(tab: TabSchema, record: BaseModel, existing: Cells | None = None) -> Cells:
    """All tab columns for `record`, keeping values of columns the model doesn't own."""
    cells: Cells = {c: (existing or {}).get(c, "") for c in tab.columns}
    for name in type(record).model_fields:
        cells[name] = to_cell(getattr(record, name))
    cells[ROW_HASH] = row_hash(tab, cells)
    return cells


def is_manually_edited(tab: TabSchema, cells: Cells) -> bool:
    stored = cells.get(ROW_HASH, "")
    return bool(stored) and stored != row_hash(tab, cells)


def _is_structured(annotation: Any) -> bool:
    if get_origin(annotation) in (Union, types.UnionType):
        return any(_is_structured(a) for a in get_args(annotation) if a is not type(None))
    origin = get_origin(annotation) or annotation
    if isinstance(origin, type):
        return issubclass(origin, dict | list | tuple | BaseModel)
    return False


def decode[M: BaseModel](model: type[M], cells: Cells) -> M:
    """Raises pydantic.ValidationError (or ValueError for bad JSON) on malformed rows."""
    data: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        raw = cells.get(name, "")
        if raw == "":
            continue  # missing -> field default (or a validation error if required)
        data[name] = json.loads(raw) if _is_structured(field.annotation) else raw
    return model.model_validate(data)
