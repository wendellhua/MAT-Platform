"""Initial MAT-Platform schema (34 tables, 62 indexes, zero physical FKs).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-01
"""

from __future__ import annotations

from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def _load_schema_statements() -> list[str]:
    repo_root = Path(__file__).resolve().parents[5]
    sql_path = repo_root / "scripts" / "sql" / "schema.sql"
    raw = sql_path.read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if not line.strip().startswith("--")]
    cleaned = "\n".join(lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def upgrade() -> None:
    conn = op.get_bind()
    for stmt in _load_schema_statements():
        conn.execute(text(stmt))


def downgrade() -> None:
    conn = op.get_bind()
    tables = [
        "notify_logs",
        "notify_rules",
        "reports",
        "prompt_versions",
        "model_call_logs",
        "agent_configs",
        "model_providers",
        "case_drafts",
        "page_edges",
        "page_fingerprint_aliases",
        "page_nodes",
        "explorations",
        "ignore_rules",
        "bug_occurrences",
        "bugs",
        "api_tokens",
        "schedules",
        "step_runs",
        "case_runs",
        "task_runs",
        "tasks",
        "env_credentials",
        "accounts",
        "suites",
        "case_assets",
        "case_versions",
        "test_cases",
        "datasets",
        "app_packages",
        "apps",
        "devices",
        "workers",
        "projects",
        "users",
    ]
    for tbl in tables:
        conn.execute(text(f"DROP TABLE IF EXISTS {tbl}"))
