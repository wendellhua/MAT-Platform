"""Storage backend abstraction and Windows-safe local filesystem implementation (PRD 5.2)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from mat_server.core.security import sign_artifact_path


class StorageBackend(ABC):
    @abstractmethod
    def put(self, rel_path: str, data: bytes) -> str: ...

    @abstractmethod
    def get(self, rel_path: str) -> bytes: ...

    @abstractmethod
    def url(self, rel_path: str, secret_key: str) -> str: ...

    @abstractmethod
    def delete(self, rel_path: str) -> None: ...


class LocalStorageBackend(StorageBackend):
    def __init__(self, root_dir: Path) -> None:
        self.root = (root_dir / "artifacts").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, rel_path: str) -> Path:
        clean = rel_path.lstrip("/\\")
        target = (self.root / clean).resolve()
        if self.root != target and self.root not in target.parents:
            raise ValueError("Invalid artifact path")
        return target

    def put(self, rel_path: str, data: bytes) -> str:
        target = self._safe_path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return rel_path.replace("\\", "/")

    def get(self, rel_path: str) -> bytes:
        return self._safe_path(rel_path).read_bytes()

    def resolve_existing(self, rel_path: str) -> Path | None:
        target = self._safe_path(rel_path)
        return target if target.is_file() else None

    def url(self, rel_path: str, secret_key: str) -> str:
        return sign_artifact_path(rel_path.replace("\\", "/"), secret_key)

    def delete(self, rel_path: str) -> None:
        target = self._safe_path(rel_path)
        if target.is_file():
            target.unlink()
