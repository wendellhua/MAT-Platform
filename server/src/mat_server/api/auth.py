"""Health and authentication endpoints (F01)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import create_access_token, verify_password, ws_tickets
from mat_server.db.session import get_db
from mat_server.models.orm import User
from mat_server.services.hub import hub
from mat_shared.ids import utc_now

router = APIRouter(prefix="/api/v1", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    await db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "db": "ok",
        "workers_online": hub.online_worker_count(),
        "version": "0.4.3",
    }


@router.post("/auth/login")
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    user = (
        await db.execute(
            select(User).where(User.username == body.username.strip(), User.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError("AUTH_INVALID", "用户名或密码错误", status_code=401)

    now = utc_now()
    user.last_login_at = now
    user.updated_at = now
    await db.commit()

    token = create_access_token(user.id, user.username, get_settings().aa_secret_key, hours=12)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": 43200,
        "user": {"id": user.id, "username": user.username},
    }


@router.post("/auth/logout", status_code=204)
async def logout(_user: User = Depends(get_current_user)) -> Response:
    return Response(status_code=204)


@router.get("/auth/me")
async def me(user: User = Depends(get_current_user)) -> dict[str, object]:
    return {
        "id": user.id,
        "username": user.username,
        "is_active": user.is_active,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


@router.post("/auth/ws-ticket")
async def issue_ws_ticket(user: User = Depends(get_current_user)) -> dict[str, object]:
    ticket = ws_tickets.issue(user.id, ttl_seconds=30)
    return {"ticket": ticket, "expires_in": 30}
