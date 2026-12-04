"""Worker configuration loaded from .env."""

from __future__ import annotations

import platform
import socket
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aa_server_url: str = "http://127.0.0.1:8000"
    aa_worker_token: str = "dev-worker-token"
    aa_worker_name: str = ""
    aa_worker_cache_dir: str = "./data/worker_cache"
    aa_adb_path: str = ""
    aa_vision_max_concurrency: int = 2
    aa_ocr_intra_op_threads: int = 2

    @property
    def aa_onnx_intra_op_threads(self) -> int:
        return self.aa_ocr_intra_op_threads

    @property
    def resolved_worker_name(self) -> str:
        if self.aa_worker_name:
            return self.aa_worker_name
        sys_tag = {"windows": "win", "darwin": "mac", "linux": "linux"}.get(
            platform.system().lower(), platform.system().lower()
        )
        return f"{sys_tag}-{socket.gethostname().lower()}"

    @property
    def host_label(self) -> str:
        return f"{socket.gethostname()} ({platform.system()} {platform.release()})"

    @property
    def ws_url(self) -> str:
        base = self.aa_server_url.rstrip("/")
        if base.startswith("https://"):
            ws_base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            ws_base = "ws://" + base[len("http://") :]
        else:
            ws_base = base
        return f"{ws_base}/ws/worker?token={self.aa_worker_token}"


@lru_cache(maxsize=1)
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()
