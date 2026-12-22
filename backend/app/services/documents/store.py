"""Document files in the organisation's Drive folder (plan §5.2).

Files never go into spreadsheet cells. Each upload is tagged with the
document's id (a Drive app property), so after an ambiguous upload failure we
can find out whether the file arrived instead of uploading it twice.
"""

import logging
from typing import Protocol
from uuid import UUID

from app.documents.files import CheckedFile
from app.integrations.google_api import GoogleApiError, GoogleTransientError
from app.integrations.google_drive import DriveClient

logger = logging.getLogger(__name__)

DOCUMENT_ID_PROPERTY = "ledgerpilot_document_id"


class DocumentStore(Protocol):
    async def put(self, document_id: UUID, file: CheckedFile) -> str:
        """Store the file; returns its storage id (the Drive file id)."""
        ...

    async def get(self, file_id: str, *, max_bytes: int) -> bytes: ...

    async def discard(self, file_id: str) -> None:
        """Best effort: undo a `put` whose record could not be saved."""
        ...


class DriveDocumentStore:
    def __init__(self, drive: DriveClient, folder_id: str) -> None:
        self._drive = drive
        self._folder = folder_id

    async def put(self, document_id: UUID, file: CheckedFile) -> str:
        tag = {DOCUMENT_ID_PROPERTY: str(document_id)}
        try:
            uploaded = await self._drive.upload(
                file.file_name,
                file.mime_type,
                file.content,
                parent_id=self._folder,
                app_properties=tag,
            )
        except GoogleTransientError:
            # The upload may have landed even though the response was lost.
            found = await self._drive.find_by_property(DOCUMENT_ID_PROPERTY, str(document_id))
            if found is None:
                raise
            return found.id
        return uploaded.id

    async def get(self, file_id: str, *, max_bytes: int) -> bytes:
        return await self._drive.download(file_id, max_bytes=max_bytes)

    async def discard(self, file_id: str) -> None:
        try:
            await self._drive.trash(file_id)
        except GoogleApiError:
            logger.warning("could not trash orphaned upload", extra={"drive_file_id": file_id})
