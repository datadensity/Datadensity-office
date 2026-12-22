"""Google Drive v3: the folders and files LedgerPilot creates.

With the `drive.file` scope these calls can only see files this app created.
"""

import json
import secrets
from dataclasses import dataclass
from typing import Any

from app.integrations.google_api import GoogleApi

FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
SPREADSHEET_MIME = "application/vnd.google-apps.spreadsheet"
FILE_FIELDS = "id,name,mimeType,trashed,webViewLink"


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    trashed: bool
    web_view_link: str | None

    @classmethod
    def from_api(cls, body: dict[str, Any]) -> "DriveFile":
        return cls(
            id=body["id"],
            name=body.get("name", ""),
            trashed=bool(body.get("trashed", False)),
            web_view_link=body.get("webViewLink"),
        )


class DriveClient:
    def __init__(self, api: GoogleApi) -> None:
        self._api = api

    async def create_folder(self, name: str) -> DriveFile:
        return await self._create({"name": name, "mimeType": FOLDER_MIME})

    async def create_spreadsheet(self, name: str, parent_id: str) -> DriveFile:
        return await self._create(
            {"name": name, "mimeType": SPREADSHEET_MIME, "parents": [parent_id]}
        )

    async def get(self, file_id: str) -> DriveFile:
        """Raises GoogleNotFound if the file is gone or not visible to this app."""
        body = await self._api.request(
            "GET", f"{FILES_URL}/{file_id}", params={"fields": FILE_FIELDS}
        )
        return DriveFile.from_api(body)

    async def upload(
        self,
        name: str,
        mime_type: str,
        content: bytes,
        *,
        parent_id: str,
        app_properties: dict[str, str] | None = None,
    ) -> DriveFile:
        """Upload a file in one multipart request.

        Not retried (a retry could store the file twice). Tag it with
        `app_properties` so that, after an ambiguous failure, the caller can
        find out with `find_by_property` whether the upload happened.
        """
        metadata: dict[str, Any] = {"name": name, "mimeType": mime_type, "parents": [parent_id]}
        if app_properties:
            metadata["appProperties"] = app_properties
        boundary = f"lp-{secrets.token_hex(12)}"
        body = b"".join(
            [
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode(),
                json.dumps(metadata).encode(),
                f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n".encode(),
                content,
                f"\r\n--{boundary}--".encode(),
            ]
        )
        res = await self._api.request(
            "POST",
            UPLOAD_URL,
            params={"uploadType": "multipart", "fields": FILE_FIELDS},
            content=body,
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            retry=False,
        )
        return DriveFile.from_api(res)

    async def find_by_property(self, key: str, value: str) -> DriveFile | None:
        """The (non-trashed) file this app tagged with key=value, if any."""
        query = (
            f"appProperties has {{ key='{_quote(key)}' and value='{_quote(value)}' }}"
            " and trashed = false"
        )
        body = await self._api.request(
            "GET", FILES_URL, params={"q": query, "fields": f"files({FILE_FIELDS})"}
        )
        files = body.get("files") or []
        return DriveFile.from_api(files[0]) if files else None

    async def download(self, file_id: str, *, max_bytes: int | None = None) -> bytes:
        """The file's contents. Raises GoogleNotFound if it is gone."""
        return await self._api.download(
            f"{FILES_URL}/{file_id}", params={"alt": "media"}, max_bytes=max_bytes
        )

    async def copy(
        self, file_id: str, name: str, *, parent_id: str, app_properties: dict[str, str]
    ) -> DriveFile:
        """Copy a file this app created (e.g. a spreadsheet backup).

        Not retried, like uploads: tag it with `app_properties` and, after an
        ambiguous failure, look for it with `find_by_property`."""
        body = await self._api.request(
            "POST",
            f"{FILES_URL}/{file_id}/copy",
            params={"fields": FILE_FIELDS},
            json={"name": name, "parents": [parent_id], "appProperties": app_properties},
            retry=False,
        )
        return DriveFile.from_api(body)

    async def rename(self, file_id: str, name: str) -> None:
        await self._api.request(
            "PATCH", f"{FILES_URL}/{file_id}", params={"fields": "id"}, json={"name": name}
        )

    async def trash(self, file_id: str) -> None:
        """Move to the bin (recoverable for 30 days), e.g. to undo an upload."""
        await self._api.request(
            "PATCH", f"{FILES_URL}/{file_id}", params={"fields": "id"}, json={"trashed": True}
        )

    async def _create(self, metadata: dict[str, Any]) -> DriveFile:
        # Not retried automatically: a retry after an ambiguous failure could
        # create a duplicate. Callers persist the ID immediately and re-run safely.
        body = await self._api.request(
            "POST", FILES_URL, params={"fields": FILE_FIELDS}, json=metadata, retry=False
        )
        return DriveFile.from_api(body)


def _quote(value: str) -> str:
    """Escape a value for a Drive query string literal."""
    return value.replace("\\", "\\\\").replace("'", "\\'")
