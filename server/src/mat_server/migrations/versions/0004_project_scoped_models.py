"""Scope model_providers and agent_configs by project_id for full multi-project isolation.

Revision ID: 0004_project_scoped_models
Revises: 0003_execution_logs
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_project_scoped_models"
down_revision = "0003_execution_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    mp_cols = {
        row[1] for row in conn.exec_driver_sql("PRAGMA table_info(model_providers)").fetchall()
    }
    if "project_id" not in mp_cols:
        op.add_column("model_providers", sa.Column("project_id", sa.String(36), nullable=True))
        op.create_index(
            "idx_model_providers_project", "model_providers", ["project_id", "deleted_at"]
        )

    ac_cols = {
        row[1] for row in conn.exec_driver_sql("PRAGMA table_info(agent_configs)").fetchall()
    }
    if "project_id" not in ac_cols:
        op.add_column("agent_configs", sa.Column("project_id", sa.String(36), nullable=True))

    conn.exec_driver_sql("DROP INDEX IF EXISTS uk_agent_configs_agent_name")
    conn.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS uk_agent_configs_proj_name ON agent_configs (project_id, agent_name)"
    )

    # Backfill existing rows to the earliest active project so existing configs stay intact
    first_proj = conn.exec_driver_sql(
        "SELECT id FROM projects WHERE deleted_at IS NULL ORDER BY created_at ASC LIMIT 1"
    ).fetchone()
    if first_proj is not None:
        pid = first_proj[0]
        conn.exec_driver_sql(
            "UPDATE model_providers SET project_id = ? WHERE project_id IS NULL", (pid,)
        )
        conn.exec_driver_sql(
            "UPDATE agent_configs SET project_id = ? WHERE project_id IS NULL", (pid,)
        )


def downgrade() -> None:
    op.drop_index("uk_agent_configs_proj_name", table_name="agent_configs")
    op.drop_column("agent_configs", "project_id")
    op.drop_index("idx_model_providers_project", table_name="model_providers")
    op.drop_column("model_providers", "project_id")
