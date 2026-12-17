"""Add missing retry_count and max_retries columns to workflow_executions

Revision ID: f6b8d0e2a4c6
Revises: e5a7c9d1f3b5
Create Date: 2026-12-17 16:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'f6b8d0e2a4c6'
down_revision: Union[str, None] = 'e5a7c9d1f3b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    existing_cols = {c['name'] for c in insp.get_columns('workflow_executions')}
    if 'retry_count' not in existing_cols:
        op.add_column(
            'workflow_executions',
            sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        )
    if 'max_retries' not in existing_cols:
        op.add_column(
            'workflow_executions',
            sa.Column('max_retries', sa.Integer(), nullable=False, server_default='3'),
        )


def downgrade() -> None:
    op.drop_column('workflow_executions', 'max_retries')
    op.drop_column('workflow_executions', 'retry_count')
