"""Authentication and request dependencies (PRD 10.1)."""

from __future__ import annotations

import jwt
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import decode_access_token
from mat_server.db.session import get_db
from mat_server.models.orm import User


async def get_current_user(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("UNAUTHORIZED", "缺少认证令牌，请先登录", status_code=401)
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token, get_settings().aa_secret_key)
    except jwt.PyJWTError as exc:
        raise AppError("UNAUTHORIZED", "认证令牌无效或已过期", status_code=401) from exc

    user_id = str(payload.get("sub") or "")
    user = (
        await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    ).scalar_one_or_none()
    if user is None:
        raise AppError("UNAUTHORIZED", "用户不存在或已停用", status_code=401)
    return user
