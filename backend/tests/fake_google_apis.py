"""In-memory stand-in for the Google Sheets v4 and Drive v3 REST endpoints.

Plugged in through httpx2.MockTransport, so the real clients, retry logic and
request encoding are exercised; only Google's servers are replaced. It mimics
the behaviour Datadensity office relies on: A1 ranges, trailing-empty trimming on
reads, append-after-table, grid limits, and batchUpdate structure requests.

Fault injection: `fail(...)` makes matching requests return an error status,
optionally *after* applying the change (a write that succeeded but whose
response was lost — the hard case for duplicate prevention).
"""

import base64
import copy as copymod
import itertools
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, unquote

import httpx2 as httpx

from app.storage.codec import column_letter


@dataclass
class Sheet:
    sheet_id: int
    title: str
    rows: list[list[str]] = field(default_factory=list)
    hidden: bool = False
    row_count: int = 1000
    column_count: int = 26
    frozen: int = 0
    protections: list[str] = field(default_factory=list)
    banding_id: int | None = None
    hidden_columns: set[int] = field(default_factory=set)


@dataclass
class Spreadsheet:
    id: str
    sheets: list[Sheet] = field(default_factory=list)

    def by_title(self, title: str) -> Sheet:
        for s in self.sheets:
            if s.title == title:
                return s
        raise KeyError(title)

    def by_id(self, sheet_id: int) -> Sheet:
        return next(s for s in self.sheets if s.sheet_id == sheet_id)


@dataclass
class Failure:
    method: str
    contains: str
    status: int
    times: int
    after_apply: bool


RANGE_RE = re.compile(r"^'((?:[^']|'')+)'(?:!(.+))?$")
CELL_RE = re.compile(r"^([A-Z]*)(\d*)$")


def _multipart(raw: bytes, content_type: str) -> tuple[dict[str, Any], bytes]:
    """(metadata, content) from a Drive multipart/related upload body."""
    boundary = content_type.split("boundary=", 1)[1].encode()
    parts = raw.split(b"--" + boundary)
    metadata = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n"))
    content = parts[2].split(b"\r\n\r\n", 1)[1]
    return metadata, content[:-2] if content.endswith(b"\r\n") else content


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def parse_range(a1: str) -> tuple[str, int, int, int | None, int | None]:
    """-> (tab, start_row0, start_col0, end_row0|None, end_col0|None), inclusive ends."""
    m = RANGE_RE.match(a1)
    if not m:
        raise ValueError(f"bad range {a1!r}")
    tab = m.group(1).replace("''", "'")
    part = m.group(2)
    if not part:
        return tab, 0, 0, None, None
    start, _, end = part.partition(":")
    end = end or start
    sc, sr = CELL_RE.match(start).groups()  # type: ignore[union-attr]
    ec, er = CELL_RE.match(end).groups()  # type: ignore[union-attr]
    return (
        tab,
        int(sr) - 1 if sr else 0,
        _col_index(sc) if sc else 0,
        int(er) - 1 if er else None,
        _col_index(ec) if ec else None,
    )


class FakeGoogleApis:
    def __init__(self) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.contents: dict[str, bytes] = {}  # uploaded file bodies
        self.spreadsheets: dict[str, Spreadsheet] = {}
        self.calls: list[tuple[str, str]] = []
        self.failures: list[Failure] = []
        self._ids = itertools.count(1)
        # Gmail: full message bodies, attachment data, and the mailbox history.
        self.gmail_address = "ada@example.com"
        self.gmail: dict[str, dict[str, Any]] = {}
        self.gmail_attachments: dict[tuple[str, str], bytes] = {}
        self.gmail_history_id = 100
        self.gmail_added: list[str] = []  # since the last history call
        self.gmail_sent: list[bytes] = []  # raw messages sent with messages/send

    # --- Test helpers ---------------------------------------------------------------

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def fail(
        self,
        method: str,
        contains: str,
        *,
        status: int = 503,
        times: int = 1,
        after_apply: bool = False,
    ) -> None:
        self.failures.append(Failure(method, contains, status, times, after_apply))

    def sheet(self, spreadsheet_id: str, title: str) -> Sheet:
        return self.spreadsheets[spreadsheet_id].by_title(title)

    def count(self, method: str, contains: str) -> int:
        return sum(1 for m, p in self.calls if m == method and contains in p)

    # --- Dispatch ---------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("authorization", "").startswith("Bearer access-"):
            return httpx.Response(401, json={"error": {"message": "Invalid Credentials"}})
        raw = request.url.raw_path.decode()
        path = unquote(raw.split("?", 1)[0])
        query = parse_qs(raw.split("?", 1)[1]) if "?" in raw else {}
        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/related"):
            body = _multipart(request.content, content_type)
        else:
            body = json.loads(request.content) if request.content else {}
        self.calls.append((request.method, path))

        failure = next(
            (
                f
                for f in self.failures
                if f.times > 0 and f.method == request.method and f.contains in path
            ),
            None,
        )
        if failure and not failure.after_apply:
            failure.times -= 1
            return httpx.Response(failure.status, json={"error": {"message": "injected"}})

        response = self._route(request.method, path, query, body)
        if failure and failure.after_apply:
            failure.times -= 1
            return httpx.Response(
                failure.status, json={"error": {"message": "injected after apply"}}
            )
        return response

    def add_mail(
        self,
        message_id: str,
        *,
        sender: str,
        subject: str,
        text: str = "",
        files: list[tuple[str, str, bytes]] | None = None,
        labels: tuple[str, ...] = ("INBOX",),
        received: datetime | None = None,
        arrived: bool = True,
        to: str = "",
    ) -> None:
        """A message arrives in the fake mailbox (now, unless `received` says when).
        With arrived=False it was already there: in the mailbox and its search, but
        not in the history of new mail."""
        parts: list[dict[str, Any]] = [
            {"mimeType": "text/plain", "body": {"data": _b64(text.encode())}}
        ]
        for index, (name, mime, content) in enumerate(files or []):
            aid = f"att-{message_id}-{index}"
            self.gmail_attachments[(message_id, aid)] = content
            parts.append(
                {
                    "mimeType": mime,
                    "filename": name,
                    "body": {"attachmentId": aid, "size": len(content)},
                }
            )
        self.gmail[message_id] = {
            "id": message_id,
            "threadId": f"thread-{message_id}",
            "labelIds": list(labels),
            "internalDate": str(int((received.timestamp() if received else time.time()) * 1000)),
            "snippet": text[:100],
            "payload": {
                "mimeType": "multipart/mixed",
                "headers": [
                    {"name": "From", "value": sender},
                    {"name": "Subject", "value": subject},
                    *([{"name": "To", "value": to}] if to else []),
                ],
                "parts": parts,
            },
        }
        if arrived:
            self.gmail_history_id += 1
            self.gmail_added.append(message_id)

    def _search(self, q: str, limit: int) -> list[str]:
        """Enough of Gmail's search: "in:inbox newer_than:Nd" (or in:sent), the whole
        mailbox between two moments (newest first), or words joined by OR (a `from:`
        filter compares the sender)."""
        if q.startswith("-in:drafts -in:chats"):
            after = re.search(r"after:(\d+)", q)
            before = re.search(r"before:(\d+)", q)
            hidden = {"DRAFT", "SPAM", "TRASH", "CHAT"}
            found = [
                (int(msg["internalDate"]) // 1000, i)
                for i, msg in self.gmail.items()
                if not hidden & set(msg["labelIds"])
            ]
            return [
                i
                for at, i in sorted(found, reverse=True)
                if (not after or at > int(after[1])) and (not before or at < int(before[1]))
            ][:limit]
        if q.startswith("in:sent"):
            return [i for i, msg in self.gmail.items() if "SENT" in msg["labelIds"]][:limit]
        if m := re.fullmatch(r"in:inbox newer_than:(\d+)d", q):
            since = (time.time() - int(m.group(1)) * 86400) * 1000
            return [
                i
                for i, msg in self.gmail.items()
                if "INBOX" in msg["labelIds"] and int(msg["internalDate"]) >= since
            ][:limit]
        sender = re.search(r"from:(\S+)", q)
        words = [
            w.strip("()").lower()
            for w in re.sub(r"\b(from|after|before):\S+", "", q).split()
            if w != "OR"
        ]
        found = []
        for i, msg in self.gmail.items():
            heads = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}
            text = " ".join(
                [heads.get("subject", ""), msg["snippet"]]
                + [
                    base64.urlsafe_b64decode(p["body"]["data"] + "==").decode()
                    for p in msg["payload"]["parts"]
                    if p["mimeType"] == "text/plain"
                ]
            ).lower()
            if sender and sender.group(1).lower() not in heads.get("from", "").lower():
                continue
            if any(w in text for w in words if w):
                found.append(i)
        return found[:limit]

    def _gmail(
        self, method: str, path: str, body: Any = None, query: dict[str, list[str]] | None = None
    ) -> httpx.Response:
        query = query or {}
        rest = path.removeprefix("/gmail/v1/users/me/")
        if rest == "messages/send" and method == "POST":
            raw = body["raw"]
            self.gmail_sent.append(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
            return httpx.Response(200, json={"id": f"sent-{len(self.gmail_sent)}"})
        if rest == "profile":
            return httpx.Response(
                200,
                json={"emailAddress": self.gmail_address, "historyId": str(self.gmail_history_id)},
            )
        if rest == "messages":
            q = query.get("q", [""])[0]
            limit = int(query.get("maxResults", ["100"])[0])
            if q.startswith("in:inbox newer_than"):  # the first sync starts the history
                self.gmail_added = []
            return httpx.Response(
                200, json={"messages": [{"id": i} for i in self._search(q, limit)]}
            )
        if rest == "history":
            added, self.gmail_added = self.gmail_added, []
            return httpx.Response(
                200,
                json={
                    "historyId": str(self.gmail_history_id),
                    "history": [{"messagesAdded": [{"message": {"id": i}}]} for i in added],
                },
            )
        if m := re.fullmatch(r"messages/([^/]+)/attachments/([^/]+)", rest):
            data = self.gmail_attachments.get((m.group(1), m.group(2)))
            if data is None:
                return httpx.Response(404, json={"error": {"message": "Not Found"}})
            return httpx.Response(200, json={"size": len(data), "data": _b64(data)})
        if m := re.fullmatch(r"messages/([^/]+)", rest):
            msg = self.gmail.get(m.group(1))
            if msg is None:
                return httpx.Response(404, json={"error": {"message": "Not Found"}})
            return httpx.Response(200, json=msg)
        return httpx.Response(404, json={"error": {"message": f"no route {method} {path}"}})

    def _route(
        self, method: str, path: str, query: dict[str, list[str]], body: Any
    ) -> httpx.Response:
        if path.startswith("/gmail/v1/"):
            return self._gmail(method, path, body, query)
        if path == "/drive/v3/files" and method == "POST":
            return self._drive_create(body)
        if path == "/upload/drive/v3/files" and method == "POST":
            metadata, content = body
            response = self._drive_create(metadata)
            self.contents[response.json()["id"]] = content
            return response
        if (m := re.fullmatch(r"/upload/drive/v3/files/([^/]+)", path)) and method == "PATCH":
            f = self.files.get(m.group(1))
            if f is None:
                return httpx.Response(404, json={"error": {"message": "File not found"}})
            metadata, content = body
            f.update(metadata)
            self.contents[f["id"]] = content
            return httpx.Response(200, json={"id": f["id"]})
        if path == "/drive/v3/files" and method == "GET":
            return self._drive_search(query.get("q", [""])[0])
        if (m := re.fullmatch(r"/drive/v3/files/([^/]+)/copy", path)) and method == "POST":
            return self._drive_copy(m.group(1), body)
        if m := re.fullmatch(r"/drive/v3/files/([^/]+)", path):
            f = self.files.get(m.group(1))
            if f is None:
                return httpx.Response(404, json={"error": {"message": "File not found"}})
            if method == "PATCH":
                f.update(body or {})
                if add := query.get("addParents"):
                    removed = set(",".join(query.get("removeParents", [])).split(","))
                    f["parents"] = [p for p in f["parents"] if p not in removed] + add
                    f["parents"] = list(dict.fromkeys(f["parents"]))
            if method == "GET" and query.get("alt") == ["media"]:
                return httpx.Response(200, content=self.contents.get(f["id"], b""))
            return httpx.Response(200, json=f)

        m = re.fullmatch(r"/v4/spreadsheets/([^/:]+)(.*)", path)
        if not m or m.group(1) not in self.spreadsheets:
            return httpx.Response(
                404, json={"error": {"message": "Requested entity was not found."}}
            )
        ss, rest = self.spreadsheets[m.group(1)], m.group(2)
        try:
            if rest == "" and method == "GET":
                return httpx.Response(200, json=self._metadata(ss))
            if rest == ":batchUpdate":
                self._batch_update(ss, body["requests"])
                return httpx.Response(200, json={"replies": []})
            if rest == "/values:batchGet":
                ranges = query.get("ranges", [])
                return httpx.Response(
                    200, json={"valueRanges": [self._read(ss, r) for r in ranges]}
                )
            if rest == "/values:batchUpdate":
                for item in body["data"]:
                    self._write(ss, item["range"], item["values"])
                return httpx.Response(200, json={})
            if rest.startswith("/values/") and rest.endswith(":append"):
                return httpx.Response(200, json=self._append(ss, rest[8:-7], body["values"]))
            if rest.startswith("/values/") and method == "PUT":
                tab, r0, _, r1, _ = parse_range(rest[8:])
                if (r1 if r1 is not None else r0) >= ss.by_title(tab).row_count:
                    return httpx.Response(
                        400,
                        json={"error": {"message": f"Range ('{tab}') exceeds grid limits."}},
                    )
                self._write(ss, rest[8:], body["values"])
                return httpx.Response(200, json={})
            if rest.startswith("/values/") and method == "GET":
                return httpx.Response(200, json=self._read(ss, rest[8:]))
        except (KeyError, ValueError) as exc:
            return httpx.Response(400, json={"error": {"message": f"Bad request: {exc}"}})
        return httpx.Response(404, json={"error": {"message": f"no route {method} {path}"}})

    # --- Drive --------------------------------------------------------------------------

    def _drive_create(self, body: dict[str, Any]) -> httpx.Response:
        file_id = f"file-{next(self._ids)}"
        f = {
            "id": file_id,
            "name": body["name"],
            "mimeType": body["mimeType"],
            "parents": body.get("parents", ["root"]),
            "trashed": False,
            "webViewLink": f"https://drive.test/{file_id}",
            "appProperties": body.get("appProperties", {}),
        }
        self.files[file_id] = f
        if body["mimeType"] == "application/vnd.google-apps.spreadsheet":
            self.spreadsheets[file_id] = Spreadsheet(file_id, [Sheet(0, "Sheet1")])
        return httpx.Response(200, json=f)

    def _drive_copy(self, source_id: str, body: dict[str, Any]) -> httpx.Response:
        source = self.files.get(source_id)
        if source is None or source["trashed"]:
            return httpx.Response(404, json={"error": {"message": "File not found"}})
        response = self._drive_create({"mimeType": source["mimeType"], **body})
        if source_id in self.spreadsheets:
            copy = copymod.deepcopy(self.spreadsheets[source_id])
            copy.id = response.json()["id"]
            self.spreadsheets[copy.id] = copy
        return response

    def _drive_search(self, q: str) -> httpx.Response:
        if q == "trashed = false":
            return httpx.Response(
                200, json={"files": [f for f in self.files.values() if not f["trashed"]]}
            )
        m = re.search(r"key='([^']*)' and value='([^']*)'", q)
        found = [
            f
            for f in self.files.values()
            if m and f.get("appProperties", {}).get(m.group(1)) == m.group(2) and not f["trashed"]
        ]
        return httpx.Response(200, json={"files": found})

    # --- Sheets structure ---------------------------------------------------------------

    def _metadata(self, ss: Spreadsheet) -> dict[str, Any]:
        return {
            "spreadsheetId": ss.id,
            "sheets": [
                {
                    "properties": {
                        "sheetId": s.sheet_id,
                        "title": s.title,
                        "hidden": s.hidden,
                        "gridProperties": {
                            "rowCount": s.row_count,
                            "columnCount": s.column_count,
                            "frozenRowCount": s.frozen,
                        },
                    },
                    "protectedRanges": [
                        {"protectedRangeId": i, "description": d, "range": {"sheetId": s.sheet_id}}
                        for i, d in enumerate(s.protections)
                    ],
                    "bandedRanges": (
                        [{"bandedRangeId": s.banding_id}] if s.banding_id is not None else []
                    ),
                }
                for s in ss.sheets
            ],
        }

    def _batch_update(self, ss: Spreadsheet, requests: list[dict[str, Any]]) -> None:
        for req in requests:
            ((kind, spec),) = req.items()
            if kind == "addSheet":
                p = spec["properties"]
                if any(s.sheet_id == p["sheetId"] or s.title == p["title"] for s in ss.sheets):
                    raise ValueError("duplicate sheet")
                grid = p.get("gridProperties", {})
                ss.sheets.append(
                    Sheet(
                        p["sheetId"],
                        p["title"],
                        hidden=p.get("hidden", False),
                        row_count=grid.get("rowCount", 1000),
                        column_count=grid.get("columnCount", 26),
                        frozen=grid.get("frozenRowCount", 0),
                    )
                )
            elif kind == "updateSheetProperties":
                p = spec["properties"]
                s = ss.by_id(p["sheetId"])
                grid = p.get("gridProperties", {})
                if "hidden" in p:
                    s.hidden = p["hidden"]
                if "index" in p:
                    ss.sheets.remove(s)
                    ss.sheets.insert(min(p["index"], len(ss.sheets)), s)
                s.column_count = grid.get("columnCount", s.column_count)
                s.frozen = grid.get("frozenRowCount", s.frozen)
            elif kind == "addProtectedRange":
                pr = spec["protectedRange"]
                ss.by_id(pr["range"]["sheetId"]).protections.append(pr["description"])
            elif kind == "deleteSheet":
                ss.sheets.remove(ss.by_id(spec["sheetId"]))
            elif kind == "deleteDimension":
                r = spec["range"]
                assert r["dimension"] == "ROWS"
                del ss.by_id(r["sheetId"]).rows[r["startIndex"] : r["endIndex"]]
            elif kind == "repeatCell":
                ss.by_id(spec["range"]["sheetId"])  # formatting is not modelled
            elif kind == "addBanding":
                br = spec["bandedRange"]
                s = ss.by_id(br["range"]["sheetId"])
                if s.banding_id is not None:  # as Google does
                    raise ValueError("range already has alternating background colors")
                s.banding_id = 1000 + s.sheet_id
            elif kind == "updateBanding":
                pass
            elif kind == "appendDimension":
                ss.by_id(spec["sheetId"]).row_count += spec["length"]
            elif kind == "updateDimensionProperties":
                r = spec["range"]
                s = ss.by_id(r["sheetId"])
                for c in range(r["startIndex"], r["endIndex"]):
                    if spec["properties"].get("hiddenByUser"):
                        s.hidden_columns.add(c)
                    else:
                        s.hidden_columns.discard(c)
            else:
                raise ValueError(f"unsupported request {kind}")

    # --- Values -------------------------------------------------------------------------

    def _read(self, ss: Spreadsheet, a1: str) -> dict[str, Any]:
        tab, r0, c0, r1, c1 = parse_range(a1)
        sheet = ss.by_title(tab)
        out = []
        last_row = len(sheet.rows) - 1 if r1 is None else min(r1, len(sheet.rows) - 1)
        for r in range(r0, last_row + 1):
            row = sheet.rows[r]
            cells = row[c0 : (c1 + 1 if c1 is not None else None)]
            while cells and cells[-1] == "":
                cells = cells[:-1]
            out.append(cells)
        while out and not out[-1]:
            out.pop()
        result: dict[str, Any] = {"range": a1}
        if out:
            result["values"] = out
        return result

    def _write(self, ss: Spreadsheet, a1: str, values: list[list[Any]]) -> None:
        tab, r0, c0, _, _ = parse_range(a1)
        sheet = ss.by_title(tab)
        for i, row in enumerate(values):
            r = r0 + i
            if r >= sheet.row_count:
                raise ValueError("exceeds grid limits")
            for j, v in enumerate(row):
                c = c0 + j
                if c >= sheet.column_count:
                    raise ValueError("exceeds grid limits")
                while len(sheet.rows) <= r:
                    sheet.rows.append([])
                cells = sheet.rows[r]
                while len(cells) <= c:
                    cells.append("")
                cells[c] = "" if v is None else str(v)

    def _append(self, ss: Spreadsheet, a1: str, values: list[list[Any]]) -> dict[str, Any]:
        tab, *_ = parse_range(a1)
        sheet = ss.by_title(tab)
        last = max((i for i, r in enumerate(sheet.rows) if any(r)), default=-1)
        start = last + 1
        sheet.row_count = max(sheet.row_count, start + len(values))  # INSERT_ROWS grows the grid
        self._write(ss, f"'{tab}'!A{start + 1}", values)
        width = max(len(r) for r in values)
        end = f"{column_letter(width - 1)}{start + len(values)}"
        return {"updates": {"updatedRange": f"'{tab}'!A{start + 1}:{end}"}}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")
