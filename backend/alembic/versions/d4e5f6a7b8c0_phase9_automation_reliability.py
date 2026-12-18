"""phase 9 automation conditions, autonomy levels, leases, retries, and idempotency

Revision ID: d4e5f6a7b8c0
Revises: c3d4e5f6a7b9
Create Date: 2026-12-17 18:45:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d4e5f6a7b8c0"
down_revision = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("automation_rules", sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"))
    op.add_column("automation_rules", sa.Column("autonomy_level", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("automation_rules", sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("automation_rules", sa.Column("lease_owner", sa.String(length=80), nullable=True))
    op.add_column("automation_rules", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("automation_rules", sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("automation_rules", sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"))
    op.create_index("ix_automation_rules_next_run_at", "automation_rules", ["next_run_at"])

    op.add_column("automation_trigger_logs", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("automation_trigger_logs", sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("automation_trigger_logs", sa.Column("error_message", sa.Text(), nullable=True))
    op.create_index("ix_automation_trigger_logs_idempotency_key", "automation_trigger_logs", ["idempotency_key"])


def downgrade() -> None:
    op.drop_index("ix_automation_trigger_logs_idempotency_key", table_name="automation_trigger_logs")
    op.drop_column("automation_trigger_logs", "error_message")
    op.drop_column("automation_trigger_logs", "attempt")
    op.drop_column("automation_trigger_logs", "idempotency_key")

    op.drop_index("ix_automation_rules_next_run_at", table_name="automation_rules")
    op.drop_column("automation_rules", "max_retries")
    op.drop_column("automation_rules", "retry_count")
    op.drop_column("automation_rules", "lease_expires_at")
    op.drop_column("automation_rules", "lease_owner")
    op.drop_column("automation_rules", "next_run_at")
    op.drop_column("automation_rules", "autonomy_level")
    op.drop_column("automation_rules", "conditions")
