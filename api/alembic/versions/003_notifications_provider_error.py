"""Add provider_code and error_detail to notifications for honest Twilio error tracking

Revision ID: 003_notifications_provider_error
Revises: 002_pgvector_1536_embeddings
Create Date: 2026-12-13 12:45:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "003_notifications_provider_error"
down_revision = "002_pgvector_1536_embeddings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("provider_code", sa.String(length=32), nullable=True))
    op.add_column("notifications", sa.Column("error_detail", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "error_detail")
    op.drop_column("notifications", "provider_code")
