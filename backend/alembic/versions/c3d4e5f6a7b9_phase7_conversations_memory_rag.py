"""phase 7 conversations archive/context, memory confidence, knowledge dedup hash

Revision ID: c3d4e5f6a7b9
Revises: b2c3d4e5f6a8
Create Date: 2026-12-17 18:10:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c3d4e5f6a7b9"
down_revision = "b2c3d4e5f6a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("conversations", sa.Column("context_entity_type", sa.String(length=40), nullable=True))
    op.add_column("conversations", sa.Column("context_entity_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index("ix_conversations_is_archived", "conversations", ["is_archived"])

    op.add_column("memories", sa.Column("confidence", sa.Float(), nullable=False, server_default="0.85"))
    op.add_column("memories", sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("true")))

    op.add_column("knowledge_documents", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.create_index("ix_knowledge_documents_content_hash", "knowledge_documents", ["content_hash"])

    op.add_column("user_preferences", sa.Column("memory_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")))


def downgrade() -> None:
    op.drop_column("user_preferences", "memory_enabled")
    op.drop_index("ix_knowledge_documents_content_hash", table_name="knowledge_documents")
    op.drop_column("knowledge_documents", "content_hash")
    op.drop_column("memories", "is_verified")
    op.drop_column("memories", "confidence")
    op.drop_index("ix_conversations_is_archived", table_name="conversations")
    op.drop_column("conversations", "context_entity_id")
    op.drop_column("conversations", "context_entity_type")
    op.drop_column("conversations", "is_archived")
