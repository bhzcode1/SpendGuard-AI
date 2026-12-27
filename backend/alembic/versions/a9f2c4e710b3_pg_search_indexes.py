"""Add PostgreSQL pg_trgm and full-text search GIN indexes for sub-25ms receipt search.

Revision ID: a9f2c4e710b3
Revises: e1c7d18f48b6
Create Date: 2026-12-27 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "a9f2c4e710b3"
down_revision: str | None = "e1c7d18f48b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_receipts_fts ON receipts USING gin ("
        "to_tsvector('english', coalesce(merchant_name,'') || ' ' || "
        "coalesce(invoice_number,'') || ' ' || coalesce(category,'') || ' ' || "
        "coalesce(serial_number,'') || ' ' || coalesce(raw_text,'')))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_receipts_merchant_trgm "
        "ON receipts USING gin (merchant_name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_products_name_trgm "
        "ON products USING gin (name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_receipt_items_desc_trgm "
        "ON receipt_items USING gin (description gin_trgm_ops)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_receipt_items_desc_trgm")
    op.execute("DROP INDEX IF EXISTS ix_products_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_receipts_merchant_trgm")
    op.execute("DROP INDEX IF EXISTS ix_receipts_fts")
