"""Application settings loaded from .env (PRD 4.5)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aa_data_dir: Path = Path("./data")
    aa_db_url: str = "sqlite+aiosqlite:///./data/mat_platform.db"
    aa_secret_key: str = "dev-insecure-change-me-32-bytes-key"
    aa_admin_username: str = "admin"
    aa_admin_password: str = "demo123"
    aa_worker_token: str = "dev-worker-token"
    aa_server_url: str = "http://127.0.0.1:8000"
    aa_public_base_url: str = "http://127.0.0.1:8000"
    aa_adb_path: str = ""
    aa_aapt2_path: str = ""
    aa_apk_parse_concurrency: int = 1
    aa_vision_max_concurrency: int = 2
    aa_ocr_intra_op_threads: int = 2
    aa_heal_min_confidence: float = 0.80
    aa_assert_min_confidence: float = 0.70
    aa_fingerprint_distance: int = 6
    aa_artifact_retention_days: int = 30
    aa_passed_artifact_days: int = 7
    aa_issue_artifact_days: int = 30

    # Optional seed model for local dev/testing (kept strictly in local .env)
    aa_seed_model_name: str = ""
    aa_seed_model_base_url: str = ""
    aa_seed_model_id: str = ""
    aa_seed_model_api_key: str = ""

    @property
    def data_dir_resolved(self) -> Path:
        p = self.aa_data_dir.resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
