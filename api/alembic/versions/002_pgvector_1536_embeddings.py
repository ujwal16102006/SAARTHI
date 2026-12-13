"""Upgrade approved_documents.embedding to vector(1536) for text-embedding-3-small & text-embedding-ada-002

Revision ID: 002_pgvector_1536_embeddings
Revises: 001_initial_schema
Create Date: 2026-12-13 01:55:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "002_pgvector_1536_embeddings"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "approved_documents",
        sa.Column(
            "embedding_model",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'local-multilingual-1536'"),
        ),
    )
    op.add_column(
        "approved_documents",
        sa.Column(
            "embedding_dim",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1536"),
        ),
    )
    # Existing 384-dim local embeddings must be cleared before altering vector dimension
    op.execute("UPDATE approved_documents SET embedding = NULL")
    op.execute("ALTER TABLE approved_documents ALTER COLUMN embedding TYPE vector(1536)")


def downgrade() -> None:
    op.execute("UPDATE approved_documents SET embedding = NULL")
    op.execute("ALTER TABLE approved_documents ALTER COLUMN embedding TYPE vector(384)")
    op.drop_column("approved_documents", "embedding_dim")
    op.drop_column("approved_documents", "embedding_model")
