"""Documents (plan §5).

GET   /organizations/{id}/documents                ?show=active|inbox|archived &q=
POST  /organizations/{id}/documents                multipart: file
GET   /organizations/{id}/documents/{did}          document, extraction, review, proposal
GET   /organizations/{id}/documents/{did}/file     the original file (inline)
POST  /organizations/{id}/documents/{did}/reprocess
POST  /organizations/{id}/documents/{did}/archive  {version}
POST  /organizations/{id}/documents/{did}/restore  {version}
POST  /organizations/{id}/documents/{did}/link     {entity, record_id, version}

Records are created from a document through the normal expense and invoice
endpoints with `document_id` in the body; that links them both ways.
"""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Response, UploadFile, status

from app.api.deps import DocumentsDep, SettingsDep
from app.api.schemas.documents import DocumentDetailOut, DocumentOut, LinkIn
from app.core.rate_limit import RateLimit
from app.services.documents.service import DocumentFilter
from app.services.finance.inputs import VersionIn

router = APIRouter(prefix="/organizations/{organization_id}/documents", tags=["documents"])


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    documents: DocumentsDep, show: DocumentFilter = DocumentFilter.ACTIVE, q: str | None = None
) -> list[DocumentOut]:
    return [DocumentOut.of(d) for d in await documents.search(show=show, q=q)]


# Each upload is stored in Drive and read by the AI (billed).
@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[RateLimit("upload", per_minute=60, by="user")],
)
async def upload_document(
    documents: DocumentsDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description="PDF, JPEG or PNG")],
) -> DocumentOut:
    # Read one byte past the limit: enough to reject an oversized file without
    # holding all of it in memory.
    content = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return DocumentOut.of(await documents.upload(content, file.filename))


@router.get("/{document_id}", response_model=DocumentDetailOut)
async def get_document(document_id: uuid.UUID, documents: DocumentsDep) -> DocumentDetailOut:
    return DocumentDetailOut.of(await documents.detail(document_id))


@router.get("/{document_id}/file")
async def document_file(
    document_id: uuid.UUID, documents: DocumentsDep, settings: SettingsDep
) -> Response:
    doc, content = await documents.content(document_id)
    return Response(
        content,
        media_type=doc.mime_type,  # sniffed on upload: always PDF, PNG or JPEG
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(doc.file_name)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
            # Shown in an iframe on the frontend: only its origins may frame it.
            # (No default-src: it can break the browser's own PDF viewer.)
            "Content-Security-Policy": "frame-ancestors " + " ".join(settings.cors_origins),
        },
    )


@router.post("/{document_id}/reprocess", response_model=DocumentOut)
async def reprocess_document(document_id: uuid.UUID, documents: DocumentsDep) -> DocumentOut:
    return DocumentOut.of(await documents.reprocess(document_id))


@router.post("/{document_id}/archive", response_model=DocumentOut)
async def archive_document(
    document_id: uuid.UUID, body: VersionIn, documents: DocumentsDep
) -> DocumentOut:
    return DocumentOut.of(await documents.set_archived(document_id, True, version=body.version))


@router.post("/{document_id}/restore", response_model=DocumentOut)
async def restore_document(
    document_id: uuid.UUID, body: VersionIn, documents: DocumentsDep
) -> DocumentOut:
    return DocumentOut.of(await documents.set_archived(document_id, False, version=body.version))


@router.post("/{document_id}/link", response_model=DocumentOut)
async def link_document(
    document_id: uuid.UUID, body: LinkIn, documents: DocumentsDep
) -> DocumentOut:
    doc = await documents.link(document_id, body.entity, body.record_id, version=body.version)
    return DocumentOut.of(doc)
