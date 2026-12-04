"""Security utilities: bcrypt, JWT, AES-256-GCM, HMAC artifact URLs, one-time WS tickets."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from mat_shared.ids import new_id


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def _derive_aes_key(secret_key: str) -> bytes:
    return hashlib.sha256(f"mat-aes256:{secret_key}".encode()).digest()


def encrypt_secret(plain: str, secret_key: str) -> str:
    if not plain:
        return ""
    aes = AESGCM(_derive_aes_key(secret_key))
    nonce = os.urandom(12)
    ct = aes.encrypt(nonce, plain.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_secret(token: str, secret_key: str) -> str:
    if not token:
        return ""
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, ct = raw[:12], raw[12:]
    aes = AESGCM(_derive_aes_key(secret_key))
    return aes.decrypt(nonce, ct, None).decode("utf-8")


def create_access_token(user_id: str, username: str, secret_key: str, hours: int = 12) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "username": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=hours)).timestamp()),
    }
    return jwt.encode(payload, secret_key, algorithm="HS256")


def decode_access_token(token: str, secret_key: str) -> dict[str, Any]:
    return jwt.decode(token, secret_key, algorithms=["HS256"])


def sign_artifact_path(rel_path: str, secret_key: str, ttl_seconds: int = 3600) -> str:
    exp = int(time.time()) + ttl_seconds
    msg = f"{rel_path}:{exp}".encode()
    sig = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"/api/v1/artifacts/{rel_path}?exp={exp}&sig={sig}"


def verify_artifact_signature(rel_path: str, exp: int, sig: str, secret_key: str) -> bool:
    if exp < int(time.time()):
        return False
    msg = f"{rel_path}:{exp}".encode()
    expected = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


class OneTimeTicketStore:
    """In-memory 30s one-time WebSocket ticket store (A3)."""

    def __init__(self) -> None:
        self._tickets: dict[str, tuple[str, float]] = {}

    def issue(self, user_id: str, ttl_seconds: int = 30) -> str:
        self._purge()
        ticket = new_id()
        self._tickets[ticket] = (user_id, time.time() + ttl_seconds)
        return ticket

    def consume(self, ticket: str) -> str | None:
        self._purge()
        item = self._tickets.pop(ticket, None)
        if not item:
            return None
        user_id, exp = item
        return user_id if exp >= time.time() else None

    def _purge(self) -> None:
        now = time.time()
        expired = [k for k, (_, exp) in self._tickets.items() if exp < now]
        for k in expired:
            self._tickets.pop(k, None)


ws_tickets = OneTimeTicketStore()
