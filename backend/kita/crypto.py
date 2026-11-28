"""Encrypt channel credentials at rest (Fernet, key from KITA_FERNET_KEY)."""

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from kita.config import get_settings


class CredentialsUnavailable(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = get_settings().fernet_key
    if not key:
        raise CredentialsUnavailable("KITA_FERNET_KEY isn't set, so credentials can't be stored")
    return Fernet(key.encode())


def encrypt(data: dict[str, Any]) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt(token: str) -> dict[str, Any]:
    try:
        value: dict[str, Any] = json.loads(_fernet().decrypt(token.encode()))
        return value
    except InvalidToken as exc:
        raise CredentialsUnavailable("stored credentials can't be decrypted with this key") from exc
