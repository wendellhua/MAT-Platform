"""Time-ordered UUIDv7 generator and UTC timestamp helpers."""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime


def new_id() -> str:
    """Generate a time-ordered RFC 9562 UUIDv7 string (36 chars)."""
    unix_ms = int(time.time() * 1000)
    rand_bytes = os.urandom(10)
    b = bytearray(16)
    b[0] = (unix_ms >> 40) & 0xFF
    b[1] = (unix_ms >> 32) & 0xFF
    b[2] = (unix_ms >> 24) & 0xFF
    b[3] = (unix_ms >> 16) & 0xFF
    b[4] = (unix_ms >> 8) & 0xFF
    b[5] = unix_ms & 0xFF
    b[6] = (rand_bytes[0] & 0x0F) | 0x70  # version 7
    b[7] = rand_bytes[1]
    b[8] = (rand_bytes[2] & 0x3F) | 0x80  # variant 10
    b[9:16] = rand_bytes[3:10]
    return str(uuid.UUID(bytes=bytes(b)))


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utc_now_iso() -> str:
    """Return UTC ISO-8601 string with Z suffix."""
    return utc_now().isoformat().replace("+00:00", "Z")
