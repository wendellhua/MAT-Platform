"""Add hardware_json column to devices table for model/brand/SoC/RAM details.

Revision ID: 0002_device_hardware_json
Revises: 0001_initial_schema
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_device_hardware_json"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(devices)").fetchall()}
    if "hardware_json" not in cols:
        op.add_column(
            "devices",
            sa.Column("hardware_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )


def downgrade() -> None:
    op.drop_column("devices", "hardware_json")
