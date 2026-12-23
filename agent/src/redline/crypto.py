"""Encrypt the API keys people store for their installation.

AES-256-GCM with a server secret, REDLINE_SECRET_KEY (32 random bytes, base64):

    openssl rand -base64 32

A stored value looks like `v1.<base64url(nonce + ciphertext + tag)>`. The installation id
is authenticated along with the key, so a ciphertext copied into another installation's
row fails to decrypt instead of handing that installation someone else's key. The format
is plain AES-GCM, so the dashboard (Node's crypto module) can read and write it too.
"""

import base64
import binascii
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "v1."


class SecretError(Exception):
    pass


def _key(secret: str | None = None) -> bytes:
    raw = secret if secret is not None else os.environ.get("REDLINE_SECRET_KEY")
    if not raw:
        raise SecretError("Set REDLINE_SECRET_KEY to store API keys (create one with: openssl rand -base64 32).")
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SecretError("REDLINE_SECRET_KEY must be base64 (create one with: openssl rand -base64 32).") from exc
    if len(key) != 32:
        raise SecretError(f"REDLINE_SECRET_KEY must decode to 32 bytes, not {len(key)}.")
    return key


def encrypt(plaintext: str, installation_id: int, *, secret: str | None = None) -> str:
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(_key(secret)).encrypt(nonce, plaintext.encode(), _aad(installation_id))
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def decrypt(token: str, installation_id: int, *, secret: str | None = None) -> str:
    if not token.startswith(PREFIX):
        raise SecretError("stored key is in an unknown format")
    try:
        blob = base64.urlsafe_b64decode(token[len(PREFIX) :])
        return AESGCM(_key(secret)).decrypt(blob[:12], blob[12:], _aad(installation_id)).decode()
    except (InvalidTag, binascii.Error, ValueError) as exc:
        raise SecretError(
            "stored key can't be decrypted: wrong REDLINE_SECRET_KEY, or it belongs to another installation"
        ) from exc


def _aad(installation_id: int) -> bytes:
    return f"redline-installation:{installation_id}".encode()
