"""Signed artifact streaming endpoint (A3)."""

from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import verify_artifact_signature
from mat_server.storage.local import LocalStorageBackend

router = APIRouter(prefix="/api/v1", tags=["artifacts"])


_MEDIA_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
}


@router.get("/artifacts/{file_path:path}")
async def get_artifact(
    file_path: str,
    exp: int = Query(...),
    sig: str = Query(...),
) -> FileResponse:
    settings = get_settings()
    if not verify_artifact_signature(file_path, exp, sig, settings.aa_secret_key):
        raise AppError("UNAUTHORIZED", "产物签名无效或已过期", status_code=401)
    storage = LocalStorageBackend(settings.data_dir_resolved)
    try:
        resolved = storage.resolve_existing(file_path)
    except ValueError as exc:
        raise AppError("BAD_REQUEST", "非法产物路径", status_code=400) from exc
    if resolved is None:
        raise AppError("NOT_FOUND", "产物文件不存在", status_code=404)
    media_type = _MEDIA_TYPES.get(resolved.suffix.lower())
    return FileResponse(resolved, media_type=media_type)
