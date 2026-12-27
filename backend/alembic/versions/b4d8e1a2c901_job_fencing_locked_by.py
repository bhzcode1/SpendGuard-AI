"""Add locked_by fencing token column to jobs table and composite claim index.

Revision ID: b4d8e1a2c901
Revises: a9f2c4e710b3
Create Date: 2026-12-27 18:25:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4d8e1a2c901"
down_revision: str | None = "a9f2c4e710b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("locked_by", sa.String(length=120), nullable=True))
    op.create_index("ix_jobs_status_locked_at", "jobs", ["status", "locked_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_status_locked_at", table_name="jobs")
    op.drop_column("jobs", "locked_by")
