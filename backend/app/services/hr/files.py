"""Employee files in the organisation's Drive (D-048).

    Datadensity office — <organisation>/
      HR/
        <code> <name>/     photo, Aadhaar, PAN, E-ID card, joining letter,
                           reimbursement receipts (D-049)

Folders and files are tagged (Drive app properties) with the employee id and
the kind of file, so they are found again after a rename, and a lost upload
response is checked before uploading twice. The Drive arrange pass (D-044)
only moves files it knows, so it leaves these alone.
"""

import logging
from enum import StrEnum
from uuid import UUID

from app.finance.drive_layout import folder_name
from app.integrations.google_api import GoogleApiError, GoogleTransientError
from app.integrations.google_drive import DriveClient
from app.models.employees import Employee

logger = logging.getLogger(__name__)

HR_ROOT_PROPERTY = "ledgerpilot_hr_root"  # value: the organisation id
EMPLOYEE_FOLDER_PROPERTY = "ledgerpilot_employee_folder"  # value: the employee id
EMPLOYEE_FILE_PROPERTY = "ledgerpilot_employee_file"  # value: "<employee id>:<kind>"


class FileKind(StrEnum):
    PHOTO = "photo"
    AADHAAR_FRONT = "aadhaar_front"
    AADHAAR_BACK = "aadhaar_back"
    PAN = "pan"
    ID_CARD = "id_card"
    JOINING_LETTER = "joining_letter"
    RELIEVING_LETTER = "relieving_letter"


# Which Employee field holds each kind's Drive file id.
FIELD: dict[FileKind, str] = {
    FileKind.PHOTO: "photo_file_id",
    FileKind.AADHAAR_FRONT: "aadhaar_front_file_id",
    FileKind.AADHAAR_BACK: "aadhaar_back_file_id",
    FileKind.PAN: "pan_file_id",
    FileKind.ID_CARD: "id_card_file_id",
    FileKind.JOINING_LETTER: "joining_letter_file_id",
    FileKind.RELIEVING_LETTER: "relieving_letter_file_id",
}

# What the employee uploaded (shown as documents); the rest are drawn by Datadensity office.
UPLOADED = (FileKind.PHOTO, FileKind.AADHAAR_FRONT, FileKind.AADHAAR_BACK, FileKind.PAN)

LABEL: dict[FileKind, str] = {
    FileKind.PHOTO: "Photo",
    FileKind.AADHAAR_FRONT: "Aadhaar (front)",
    FileKind.AADHAAR_BACK: "Aadhaar (back)",
    FileKind.PAN: "PAN card",
    FileKind.ID_CARD: "E-ID card",
    FileKind.JOINING_LETTER: "Joining letter",
    FileKind.RELIEVING_LETTER: "Relieving letter",
}


class EmployeeFiles:
    def __init__(self, drive: DriveClient, organization_id: UUID, root_folder_id: str) -> None:
        self._drive = drive
        self._org = str(organization_id)
        self._root = root_folder_id

    async def folder(self, employee: Employee) -> str:
        """The employee's folder, made (with HR/) the first time."""
        found = await self._drive.find_by_property(EMPLOYEE_FOLDER_PROPERTY, str(employee.id))
        if found is not None:
            return found.id
        hr = await self._drive.find_by_property(HR_ROOT_PROPERTY, self._org)
        if hr is None:
            hr = await self._drive.create_folder(
                "HR", parent_id=self._root, app_properties={HR_ROOT_PROPERTY: self._org}
            )
        made = await self._drive.create_folder(
            folder_name(f"{employee.employee_code} {employee.name}", employee.employee_code),
            parent_id=hr.id,
            app_properties={EMPLOYEE_FOLDER_PROPERTY: str(employee.id)},
        )
        return made.id

    async def put(
        self,
        employee_id: UUID,
        folder_id: str,
        kind: str,  # a FileKind, or e.g. "receipt:<claim id>"
        name: str,
        mime_type: str,
        content: bytes,
        *,
        replace: str | None = None,
    ) -> str:
        """Store a file; with `replace` (an existing file id), overwrite that file."""
        tag = {EMPLOYEE_FILE_PROPERTY: f"{employee_id}:{kind}"}
        if replace:
            try:
                await self._drive.replace_content(
                    replace, mime_type, content, name=name, app_properties=tag
                )
                return replace
            except GoogleApiError:
                logger.info("replacing an employee file failed; uploading a new one")
        try:
            uploaded = await self._drive.upload(
                name, mime_type, content, parent_id=folder_id, app_properties=tag
            )
        except GoogleTransientError:
            found = await self._drive.find_by_property(
                EMPLOYEE_FILE_PROPERTY, tag[EMPLOYEE_FILE_PROPERTY]
            )
            if found is None:
                raise
            return found.id
        return uploaded.id

    async def get(self, file_id: str, *, max_bytes: int) -> bytes:
        return await self._drive.download(file_id, max_bytes=max_bytes)

    async def discard(self, file_id: str) -> None:
        """Best effort: undo an upload whose record could not be saved."""
        try:
            await self._drive.trash(file_id)
        except GoogleApiError:
            logger.warning("could not trash orphaned upload", extra={"drive_file_id": file_id})
