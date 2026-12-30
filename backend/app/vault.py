"""Local encryption for website credentials. Secrets never go to the LLM."""
from __future__ import annotations

import os
from cryptography.fernet import Fernet, InvalidToken


class VaultNotConfigured(RuntimeError):
    pass


def _cipher() -> Fernet:
    key = os.getenv("ANTON_MASTER_KEY", "").strip()
    if not key:
        raise VaultNotConfigured(
            "ANTON_MASTER_KEY is missing. Generate a Fernet key and add it to .env."
        )
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise VaultNotConfigured("ANTON_MASTER_KEY is not a valid Fernet key.") from exc


def encrypt_text(value: str) -> str:
    if not value:
        return ""
    return _cipher().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(value: str) -> str:
    if not value:
        return ""
    try:
        return _cipher().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError) as exc:
        raise VaultNotConfigured(
            "Could not decrypt credentials. Check that ANTON_MASTER_KEY matches the key used when they were saved."
        ) from exc
