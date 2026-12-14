"""add page_views table for privacy-friendly traffic analytics

Revision ID: d9b3f1a4e821
Revises: c8a4e2f7b915
Create Date: 2026-12-13

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d9b3f1a4e821"
down_revision = "c8a4e2f7b915"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "page_views",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("referrer_host", sa.Text(), nullable=True),
        sa.Column("visitor_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_page_views_day", "page_views", ["day"])
    op.create_index("ix_page_views_day_path", "page_views", ["day", "path"])
    op.create_index("ix_page_views_day_visitor", "page_views", ["day", "visitor_hash"])


def downgrade() -> None:
    op.drop_index("ix_page_views_day_visitor", table_name="page_views")
    op.drop_index("ix_page_views_day_path", table_name="page_views")
    op.drop_index("ix_page_views_day", table_name="page_views")
    op.drop_table("page_views")
