"""Small security helpers: encrypted token storage and OAuth state."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken

from ..config import settings


def _fernet() -> Fernet:
    secret = settings.load_or_create_secret()
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Stored secret could not be decrypted. Check APP_SECRET_KEY.") from exc


def new_oauth_state() -> str:
    return secrets.token_urlsafe(32)


def oauth_state_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=15)
