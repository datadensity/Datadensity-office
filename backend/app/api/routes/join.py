"""The public onboarding form (D-048). No sign-in: the link's token is the
credential. Rate limited by IP; an invalid, used or expired link always gets
the same 404.

GET   /join/{token}    who is being onboarded, the policies to accept
POST  /join/{token}    multipart: the form fields as `data` (JSON) + the files
"""

import re
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import ValidationError

from app.api.schemas.hr import OnboardedOut, OnboardingInfoOut
from app.core.errors import DomainValidationError
from app.core.rate_limit import RateLimit
from app.documents.files import MAX_IMAGE_BYTES
from app.services.hr.files import FileKind
from app.services.hr.inputs import OnboardingForm
from app.services.hr.onboarding import INVALID_LINK, InvalidLink, OnboardingService, Upload

router = APIRouter(prefix="/join", tags=["hr"])

TOKEN = r"^[A-Za-z0-9_-]{20,100}$"


def _service(request: Request) -> OnboardingService:
    state = request.app.state
    return OnboardingService(state.session_factory, state.runtime.open_hr, state.job_queue)


async def _read(file: UploadFile | None) -> Upload | None:
    if file is None:
        return None
    # One byte past the limit: enough to refuse an oversized file.
    return Upload(await file.read(MAX_IMAGE_BYTES + 1), file.filename)


@router.get(
    "/{token}",
    response_model=OnboardingInfoOut,
    dependencies=[RateLimit("join-open", per_minute=30, by="ip")],
)
async def open_link(token: str, request: Request) -> OnboardingInfoOut:
    _check_token(token)
    return OnboardingInfoOut.of(await _service(request).lookup(token))


@router.post(
    "/{token}",
    response_model=OnboardedOut,
    dependencies=[RateLimit("join-submit", per_minute=10, by="ip")],
)
async def submit(
    token: str,
    request: Request,
    data: Annotated[str, Form(max_length=20_000)],
    photo: Annotated[UploadFile | None, File()] = None,
    aadhaar_front: Annotated[UploadFile | None, File()] = None,
    aadhaar_back: Annotated[UploadFile | None, File()] = None,
    pan: Annotated[UploadFile | None, File()] = None,
) -> OnboardedOut:
    _check_token(token)
    try:
        form = OnboardingForm.model_validate_json(data)
    except ValidationError as exc:
        fields = {
            ".".join(str(p) for p in e["loc"]) or "form": e["msg"].removeprefix("Value error, ")
            for e in exc.errors()
        }
        raise DomainValidationError(
            "Some details need attention: " + "; ".join(fields.values()),
            details={"fields": fields},
        ) from None
    uploads = {
        kind: upload
        for kind, f in (
            (FileKind.PHOTO, photo),
            (FileKind.AADHAAR_FRONT, aadhaar_front),
            (FileKind.AADHAAR_BACK, aadhaar_back),
            (FileKind.PAN, pan),
        )
        if (upload := await _read(f)) is not None
    }
    done = await _service(request).submit(token, form, uploads)
    return OnboardedOut(employee_code=done.employee_code, email=done.email)


def _check_token(token: str) -> None:
    if not re.fullmatch(TOKEN, token):
        raise InvalidLink(INVALID_LINK)
