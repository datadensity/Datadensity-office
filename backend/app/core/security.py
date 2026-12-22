"""Cryptographic helpers. The only module that touches keys directly.

- Opaque tokens (sessions): random, sent to the client once, stored only as a hash.
- Encryption at rest (OAuth refresh tokens): Fernet with key rotation.
- Signed values (OAuth state cookie): itsdangerous, time-limited.
"""

import hashlib
import secrets
from base64 import urlsafe_b64encode
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import SecretStr


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pkce_pair() -> tuple[str, str]:
    """Returns (code_verifier, S256 code_challenge)."""
    verifier = new_token(48)
    challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    return verifier, challenge.decode()


def generate_encryption_key() -> str:
    return Fernet.generate_key().decode()


class DecryptionError(Exception):
    """Ciphertext could not be decrypted with any configured key."""


class TokenCipher:
    def __init__(self, keys: list[SecretStr]) -> None:
        if not keys:
            raise ValueError("At least one encryption key is required")
        self._fernet = MultiFernet([Fernet(k.get_secret_value().encode()) for k in keys])

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise DecryptionError("Unable to decrypt value") from exc

    def rotate(self, ciphertext: str) -> str:
        """Re-encrypt with the first (newest) key, whichever key encrypted it."""
        try:
            return self._fernet.rotate(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise DecryptionError("Unable to decrypt value") from exc


class InvalidSignedValue(Exception):
    """Signed value was tampered with, malformed or expired."""


class Signer:
    def __init__(self, secret: SecretStr, salt: str) -> None:
        self._serializer = URLSafeTimedSerializer(secret.get_secret_value(), salt=salt)

    def dumps(self, value: dict[str, Any]) -> str:
        return self._serializer.dumps(value)

    def loads(self, signed: str, max_age_seconds: int) -> dict[str, Any]:
        try:
            value = self._serializer.loads(signed, max_age=max_age_seconds)
        except BadSignature as exc:  # includes SignatureExpired
            raise InvalidSignedValue(str(exc)) from exc
        if not isinstance(value, dict):
            raise InvalidSignedValue("Unexpected payload")
        return value
