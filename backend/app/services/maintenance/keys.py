"""Encryption key rotation: re-encrypt every stored token with the newest key.

Procedure (docs/operations.md): prepend a new key to TOKEN_ENCRYPTION_KEYS,
deploy, run `python -m app.cli reencrypt`, then remove the old key.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import TokenCipher
from app.db.models import AccountingConnection, ChannelConnection, GoogleCredential

# (model, encrypted columns)
ENCRYPTED = [
    (GoogleCredential, ["encrypted_refresh_token"]),
    (ChannelConnection, ["encrypted_secret"]),
    (AccountingConnection, ["encrypted_refresh_token", "encrypted_access_token"]),
]


async def reencrypt_all(db: AsyncSession, cipher: TokenCipher) -> int:
    """Returns how many values were re-encrypted. Raises DecryptionError (and
    changes nothing) if a value can't be read with any configured key."""
    changed = 0
    for model, columns in ENCRYPTED:
        for row in await db.scalars(select(model)):
            for column in columns:
                value = getattr(row, column)
                if value:
                    setattr(row, column, cipher.rotate(value))
                    changed += 1
    await db.commit()
    return changed
