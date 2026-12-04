"""Apps & APK Packages repository endpoints (M03 / F04)."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.apk_parser.parser import parse_apk_isolated
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.db.session import get_db
from mat_server.models.orm import App, AppPackage, Task, User
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now
from mat_shared.rules.install_errors import INSTALL_ERROR_MAP

router = APIRouter(prefix="/api/v1", tags=["apps"])
MAX_APK_BYTES = 1024 * 1024 * 1024  # 1 GB


class PullUrlRequest(BaseModel):
    project_id: str
    source_url: str = Field(min_length=8)


def _serialize_package(
    pkg: AppPackage,
    ref_tasks: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "id": pkg.id,
        "project_id": pkg.project_id,
        "app_pk": pkg.app_pk,
        "version_name": pkg.version_name,
        "version_code": pkg.version_code,
        "sha256": pkg.sha256,
        "file_size_bytes": pkg.file_size_bytes,
        "file_path": pkg.file_path,
        "source": pkg.source,
        "source_url": pkg.source_url,
        "meta_json": pkg.meta_json,
        "referenced_tasks": ref_tasks if ref_tasks is not None else [],
        "referenced_task_count": len(ref_tasks) if ref_tasks is not None else 0,
        "created_at": pkg.created_at.isoformat(),
    }


async def _ingest_apk_file(
    *,
    db: AsyncSession,
    project_id: str,
    temp_path: Path,
    sha256_hex: str,
    file_size: int,
    source: str,
    source_url: str = "",
) -> tuple[App, AppPackage, bool]:
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)

    # Check if exact same sha256 already exists in this project
    existing_pkg = (
        await db.execute(
            select(AppPackage).where(
                AppPackage.project_id == project_id,
                AppPackage.sha256 == sha256_hex,
            )
        )
    ).scalar_one_or_none()
    if existing_pkg is not None:
        app_row = await db.get(App, existing_pkg.app_pk)
        if temp_path.is_file():
            temp_path.unlink()
        assert app_row is not None
        return app_row, existing_pkg, True

    try:
        meta = await parse_apk_isolated(
            temp_path,
            aapt2_path=settings.aa_aapt2_path,
            concurrency=settings.aa_apk_parse_concurrency,
            timeout_s=60.0,
        )
    except Exception as exc:
        if temp_path.is_file():
            temp_path.unlink()
        raise AppError("APK_PARSE_FAILED", f"APK 解析失败：{exc}", status_code=500) from exc

    pkg_name = str(meta["package_name"])
    now = utc_now()

    # Extract icon from ZIP if available
    icon_rel = ""
    icon_entry = str(meta.get("icon_zip_entry") or "")
    if icon_entry:
        try:
            with zipfile.ZipFile(temp_path, "r") as zf:
                icon_bytes = zf.read(icon_entry)
            ext = Path(icon_entry).suffix or ".png"
            icon_rel = storage.put(f"icons/{sha256_hex[:16]}{ext}", icon_bytes)
        except Exception:
            icon_rel = ""

    # Persist APK under content-addressed path
    apk_rel = f"apks/{sha256_hex}.apk"
    dest_path = storage.root / apk_rel
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if not dest_path.is_file():
        temp_path.replace(dest_path)
    elif temp_path.is_file():
        temp_path.unlink()

    app_row = (
        await db.execute(
            select(App).where(
                App.project_id == project_id,
                App.platform == "ANDROID",
                App.app_id == pkg_name,
                App.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if app_row is None:
        app_row = App(
            id=new_id(),
            project_id=project_id,
            platform="ANDROID",
            app_id=pkg_name,
            name=str(meta.get("app_name") or pkg_name),
            icon_path=icon_rel,
            created_at=now,
            updated_at=now,
        )
        db.add(app_row)
    else:
        if icon_rel and not app_row.icon_path:
            app_row.icon_path = icon_rel
        app_row.updated_at = now

    pkg_row = AppPackage(
        id=new_id(),
        project_id=project_id,
        app_pk=app_row.id,
        version_name=str(meta.get("version_name") or "0.0.0"),
        version_code=int(meta.get("version_code") or 0),
        sha256=sha256_hex,
        file_size_bytes=file_size,
        file_path=apk_rel,
        source=source,
        source_url=source_url,
        meta_json={
            "min_sdk": meta.get("min_sdk"),
            "target_sdk": meta.get("target_sdk"),
            "launch_activity": meta.get("launch_activity", ""),
            "permissions": meta.get("permissions", []),
            "abis": meta.get("abis", []),
            "parse_ms": meta.get("parse_ms", 0),
            "parser": meta.get("parser", ""),
        },
        created_at=now,
    )
    db.add(pkg_row)
    await db.commit()
    return app_row, pkg_row, False


@router.get("/apps")
async def list_apps(
    project_id: str = Query(...),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    base = select(App).where(App.project_id == project_id, App.deleted_at.is_(None))
    total = int((await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    apps = (
        (
            await db.execute(
                base.order_by(App.updated_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    app_ids = [a.id for a in apps]
    pkgs = (
        (
            await db.execute(
                select(AppPackage)
                .where(AppPackage.app_pk.in_(app_ids))
                .order_by(AppPackage.created_at.desc())
            )
        )
        .scalars()
        .all()
        if app_ids
        else []
    )
    pkg_ids = [p.id for p in pkgs]
    tasks = (
        (await db.execute(select(Task).where(Task.package_id.in_(pkg_ids)))).scalars().all()
        if pkg_ids
        else []
    )
    refs_by_pkg: dict[str, list[dict[str, str]]] = {}
    for t in tasks:
        if t.package_id:
            refs_by_pkg.setdefault(t.package_id, []).append({"id": t.id, "name": t.name})

    pkgs_by_app: dict[str, list[dict[str, Any]]] = {}
    for p in pkgs:
        pkgs_by_app.setdefault(p.app_pk, []).append(
            _serialize_package(p, refs_by_pkg.get(p.id, []))
        )

    items = [
        {
            "id": a.id,
            "project_id": a.project_id,
            "platform": a.platform,
            "app_id": a.app_id,
            "name": a.name,
            "icon_url": storage.url(a.icon_path, settings.aa_secret_key) if a.icon_path else "",
            "versions": pkgs_by_app.get(a.id, []),
            "version_count": len(pkgs_by_app.get(a.id, [])),
            "updated_at": a.updated_at.isoformat(),
        }
        for a in apps
    ]
    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "install_error_catalog": INSTALL_ERROR_MAP,
    }


@router.delete("/apps/{app_pk}", status_code=204)
async def delete_app(
    app_pk: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    app_row = await db.get(App, app_pk)
    if app_row is None or app_row.deleted_at is not None:
        raise AppError("NOT_FOUND", "应用不存在", status_code=404)
    now = utc_now()
    app_row.deleted_at = now
    app_row.updated_at = now
    await db.commit()
    return Response(status_code=204)


@router.post("/packages/upload", status_code=201)
async def upload_package(
    project_id: str = Form(...),
    file: UploadFile = File(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    tmp_dir = settings.data_dir_resolved / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"upload_{new_id()}.apk"

    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        with tmp_path.open("wb") as fp:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_APK_BYTES:
                    raise AppError("BAD_REQUEST", "APK 体积超过 1GB 限制", status_code=400)
                hasher.update(chunk)
                fp.write(chunk)
    except AppError:
        if tmp_path.is_file():
            tmp_path.unlink()
        raise

    app_row, pkg_row, dedup = await _ingest_apk_file(
        db=db,
        project_id=project_id,
        temp_path=tmp_path,
        sha256_hex=hasher.hexdigest(),
        file_size=total_bytes,
        source="UPLOAD",
    )
    return {
        "deduplicated": dedup,
        "app": {"id": app_row.id, "app_id": app_row.app_id, "name": app_row.name},
        "package": _serialize_package(pkg_row, []),
    }


@router.post("/packages/from-url", status_code=201)
async def pull_package_from_url(
    body: PullUrlRequest,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    url = body.source_url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise AppError("BAD_REQUEST", "远程包地址仅允许 http/https", status_code=400)

    settings = get_settings()
    tmp_dir = settings.data_dir_resolved / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"url_{new_id()}.apk"

    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    raise AppError(
                        "BAD_REQUEST", f"下载远程包失败：HTTP {resp.status_code}", status_code=400
                    )
                with tmp_path.open("wb") as fp:
                    async for chunk in resp.aiter_bytes(1024 * 1024):
                        total_bytes += len(chunk)
                        if total_bytes > MAX_APK_BYTES:
                            raise AppError("BAD_REQUEST", "远程 APK 超过 1GB 限制", status_code=400)
                        hasher.update(chunk)
                        fp.write(chunk)
    except AppError:
        if tmp_path.is_file():
            tmp_path.unlink()
        raise
    except Exception as exc:
        if tmp_path.is_file():
            tmp_path.unlink()
        raise AppError("BAD_REQUEST", f"拉取远程 APK 失败：{exc}", status_code=400) from exc

    app_row, pkg_row, dedup = await _ingest_apk_file(
        db=db,
        project_id=body.project_id,
        temp_path=tmp_path,
        sha256_hex=hasher.hexdigest(),
        file_size=total_bytes,
        source="URL",
        source_url=url,
    )
    return {
        "deduplicated": dedup,
        "app": {"id": app_row.id, "app_id": app_row.app_id, "name": app_row.name},
        "package": _serialize_package(pkg_row, []),
    }


@router.get("/packages")
async def list_packages(
    project_id: str = Query(...),
    app_pk: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AppPackage).where(AppPackage.project_id == project_id)
    if app_pk:
        stmt = stmt.where(AppPackage.app_pk == app_pk)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(AppPackage.created_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [_serialize_package(p) for p in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.delete("/packages/{package_id}", status_code=204)
async def delete_package(
    package_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    pkg = await db.get(AppPackage, package_id)
    if pkg is None:
        raise AppError("NOT_FOUND", "安装包版本不存在", status_code=404)

    ref_tasks = (
        (await db.execute(select(Task).where(Task.package_id == package_id))).scalars().all()
    )
    if ref_tasks:
        raise AppError(
            "PACKAGE_REFERENCED",
            f"该版本正被 {len(ref_tasks)} 个任务引用，禁止删除",
            status_code=409,
            detail={"tasks": [{"id": t.id, "name": t.name} for t in ref_tasks[:10]]},
        )

    other_sha = (
        await db.execute(
            select(AppPackage)
            .where(AppPackage.sha256 == pkg.sha256, AppPackage.id != pkg.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    file_path = pkg.file_path
    await db.delete(pkg)
    await db.commit()
    if other_sha is None and file_path:
        LocalStorageBackend(get_settings().data_dir_resolved).delete(file_path)
    return Response(status_code=204)
