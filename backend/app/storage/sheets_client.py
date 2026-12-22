"""Google Sheets v4: thin typed wrapper over the REST endpoints LedgerPilot uses.

All values are written with valueInputOption=RAW: text stays text, and a cell
starting with "=" is stored literally, never evaluated as a formula. All values
are read with UNFORMATTED_VALUE and normalised to strings (decisions.md D-014).
"""

from typing import Any
from urllib.parse import quote

from app.integrations.google_api import GoogleApi

BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets"
METADATA_FIELDS = (
    "spreadsheetId,spreadsheetUrl,properties.title,"
    "sheets(properties(sheetId,title,hidden,gridProperties(rowCount,columnCount,frozenRowCount)),"
    "protectedRanges(protectedRangeId,description,range(sheetId)))"
)
READ_OPTIONS = [
    ("valueRenderOption", "UNFORMATTED_VALUE"),
    ("dateTimeRenderOption", "FORMATTED_STRING"),
]

Rows = list[list[str]]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _normalise(values: list[list[Any]] | None) -> Rows:
    return [[_cell(v) for v in row] for row in (values or [])]


class SheetsClient:
    def __init__(self, api: GoogleApi) -> None:
        self._api = api

    async def get_metadata(self, spreadsheet_id: str) -> dict[str, Any]:
        return await self._api.request(
            "GET", f"{BASE_URL}/{spreadsheet_id}", params={"fields": METADATA_FIELDS}
        )

    async def batch_update(
        self, spreadsheet_id: str, requests: list[dict[str, Any]], *, retry: bool = True
    ) -> None:
        """Structural changes. Pass retry=False for requests that are not idempotent
        (e.g. deleting rows by position) and handle retries at the call site."""
        if requests:
            await self._api.request(
                "POST",
                f"{BASE_URL}/{spreadsheet_id}:batchUpdate",
                json={"requests": requests},
                retry=retry,
            )

    async def get_values(self, spreadsheet_id: str, a1_range: str) -> Rows:
        body = await self._api.request(
            "GET",
            f"{BASE_URL}/{spreadsheet_id}/values/{quote(a1_range, safe='')}",
            params=READ_OPTIONS,
        )
        return _normalise(body.get("values"))

    async def batch_get(self, spreadsheet_id: str, ranges: list[str]) -> list[Rows]:
        if not ranges:
            return []
        body = await self._api.request(
            "GET",
            f"{BASE_URL}/{spreadsheet_id}/values:batchGet",
            params=[("ranges", r) for r in ranges] + READ_OPTIONS,
        )
        return [_normalise(vr.get("values")) for vr in body.get("valueRanges", [])]

    async def append(self, spreadsheet_id: str, a1_range: str, rows: Rows, *, retry: bool) -> str:
        """Appends below the table in `a1_range`. Returns the range written."""
        body = await self._api.request(
            "POST",
            f"{BASE_URL}/{spreadsheet_id}/values/{quote(a1_range, safe='')}:append",
            params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
            json={"values": rows},
            retry=retry,
        )
        return str(body.get("updates", {}).get("updatedRange", ""))

    async def update(self, spreadsheet_id: str, a1_range: str, rows: Rows) -> None:
        """Overwrites exactly `a1_range`. Idempotent, so retried automatically."""
        await self._api.request(
            "PUT",
            f"{BASE_URL}/{spreadsheet_id}/values/{quote(a1_range, safe='')}",
            params={"valueInputOption": "RAW"},
            json={"values": rows},
        )

    async def batch_update_values(self, spreadsheet_id: str, data: list[tuple[str, Rows]]) -> None:
        if data:
            await self._api.request(
                "POST",
                f"{BASE_URL}/{spreadsheet_id}/values:batchUpdate",
                json={
                    "valueInputOption": "RAW",
                    "data": [{"range": r, "values": v} for r, v in data],
                },
            )
