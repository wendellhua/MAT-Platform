"""Add execution_logs table for full-lifecycle structured telemetry across modules.

Revision ID: 0003_execution_logs
Revises: 0002_device_hardware_json
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_execution_logs"
down_revision = "0002_device_hardware_json"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    tables = {
        row[0]
        for row in conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "execution_logs" not in tables:
        op.create_table(
            "execution_logs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("module", sa.String(32), nullable=False),
            sa.Column("level", sa.String(16), nullable=False, server_default="INFO"),
            sa.Column("source", sa.String(16), nullable=False, server_default="SERVER"),
            sa.Column("event_code", sa.String(64), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("detail_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("task_id", sa.String(36), nullable=True),
            sa.Column("task_run_id", sa.String(36), nullable=True),
            sa.Column("case_run_id", sa.String(36), nullable=True),
            sa.Column("step_run_id", sa.String(36), nullable=True),
            sa.Column("exploration_id", sa.String(36), nullable=True),
            sa.Column("bug_id", sa.String(36), nullable=True),
            sa.Column("device_id", sa.String(36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("idx_exec_logs_task", "execution_logs", ["task_id", "created_at"])
        op.create_index("idx_exec_logs_caserun", "execution_logs", ["case_run_id", "created_at"])
        op.create_index(
            "idx_exec_logs_exploration", "execution_logs", ["exploration_id", "created_at"]
        )
        op.create_index("idx_exec_logs_bug", "execution_logs", ["bug_id", "created_at"])
        op.create_index("idx_exec_logs_device", "execution_logs", ["device_id", "created_at"])
        op.create_index(
            "idx_exec_logs_proj_mod",
            "execution_logs",
            ["project_id", "module", "level", "created_at"],
        )


def downgrade() -> None:
    op.drop_table("execution_logs")
