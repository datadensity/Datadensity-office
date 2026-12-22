"""A user's offline Google grant, used to reach their Sheets and Drive.

Refresh tokens are encrypted before they are written and decrypted only when a
Google API call needs them (Phase 3). They never leave the backend and are
never written to Google Sheets.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import TokenCipher
from app.db.base import utc_now
from app.db.models import GoogleCredential, User
from app.integrations.google_api import GoogleReauthRequired
from app.integrations.google_oauth import DRIVE_FILE_SCOPE, GoogleOAuthClient


@dataclass(frozen=True)
class GoogleConnection:
    connected: bool
    google_email: str | None = None
    scopes: tuple[str, ...] = ()
    connected_at: str | None = None


class GoogleCredentialService:
    def __init__(self, db: AsyncSession, cipher: TokenCipher, google: GoogleOAuthClient) -> None:
        self._db = db
        self._cipher = cipher
        self._google = google

    async def store(
        self, user: User, google_email: str, refresh_token: str, scopes: frozenset[str]
    ) -> None:
        encrypted = self._cipher.encrypt(refresh_token)
        scope_str = " ".join(sorted(scopes))
        existing = await self._db.get(GoogleCredential, user.id)
        if existing:
            existing.encrypted_refresh_token = encrypted
            existing.scopes = scope_str
            existing.google_email = google_email
            existing.updated_at = utc_now()
        else:
            self._db.add(
                GoogleCredential(
                    user_id=user.id,
                    google_email=google_email,
                    encrypted_refresh_token=encrypted,
                    scopes=scope_str,
                )
            )
        await self._db.flush()

    async def status(self, user: User) -> GoogleConnection:
        cred = await self._db.get(GoogleCredential, user.id)
        if cred is None or DRIVE_FILE_SCOPE not in cred.scopes.split():
            return GoogleConnection(connected=False)
        return GoogleConnection(
            connected=True,
            google_email=cred.google_email,
            scopes=tuple(cred.scopes.split()),
            connected_at=cred.updated_at.isoformat(),
        )

    async def refresh_token_for(self, user_id: uuid.UUID) -> str:
        cred = await self._db.get(GoogleCredential, user_id)
        if cred is None or DRIVE_FILE_SCOPE not in cred.scopes.split():
            raise GoogleReauthRequired("Google Drive is not connected.")
        return self._cipher.decrypt(cred.encrypted_refresh_token)

    async def has_drive_access(self, user_id: uuid.UUID) -> bool:
        cred = await self._db.get(GoogleCredential, user_id)
        return cred is not None and DRIVE_FILE_SCOPE in cred.scopes.split()

    async def forget(self, user_id: uuid.UUID) -> None:
        """Drop a grant Google says is no longer valid (nothing to revoke)."""
        cred = await self._db.get(GoogleCredential, user_id)
        if cred is not None:
            await self._db.delete(cred)
            await self._db.flush()

    async def disconnect(self, user: User) -> None:
        cred = await self._db.get(GoogleCredential, user.id)
        if cred is None:
            return
        await self._google.revoke(self._cipher.decrypt(cred.encrypted_refresh_token))
        await self._db.delete(cred)
        await self._db.flush()
