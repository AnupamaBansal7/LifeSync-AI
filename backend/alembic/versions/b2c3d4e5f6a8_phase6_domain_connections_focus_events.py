"""phase 6 domain connections, focus sessions, and domain events

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-12-17 17:30:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b2c3d4e5f6a8"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("start_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("actual_minutes", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("tasks", sa.Column("checklist", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"))
    op.add_column("tasks", sa.Column("last_recurrence_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.create_index("ix_tasks_is_archived", "tasks", ["is_archived"])

    op.add_column("goals", sa.Column("progress_mode", sa.String(length=20), nullable=False, server_default="auto"))

    op.add_column("habits", sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("habits", sa.Column("scheduled_weekdays", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"))
    op.add_column("habits", sa.Column("target_quantity", sa.Float(), nullable=True))
    op.add_column("habits", sa.Column("unit", sa.String(length=40), nullable=True))
    op.add_column("habits", sa.Column("is_paused", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.create_foreign_key("fk_habits_goal_id", "habits", "goals", ["goal_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_habits_goal_id", "habits", ["goal_id"])

    op.add_column("habit_logs", sa.Column("status", sa.String(length=24), nullable=False, server_default="completed"))
    op.add_column("habit_logs", sa.Column("quantity_value", sa.Float(), nullable=True))

    op.add_column("calendar_events", sa.Column("external_event_id", sa.String(length=255), nullable=True))
    op.add_column("calendar_events", sa.Column("source", sa.String(length=32), nullable=False, server_default="local"))
    op.create_index("ix_calendar_events_external_event_id", "calendar_events", ["external_event_id"])

    op.create_table(
        "focus_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("planned_minutes", sa.Integer(), nullable=False, server_default="25"),
        sa.Column("break_minutes", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("elapsed_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("distractions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("calendar_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["calendar_event_id"], ["calendar_events.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_focus_sessions_user_id", "focus_sessions", ["user_id"])
    op.create_index("ix_focus_sessions_task_id", "focus_sessions", ["task_id"])
    op.create_index("ix_focus_sessions_status", "focus_sessions", ["status"])

    op.create_table(
        "domain_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=40), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="processed"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_domain_events_user_id", "domain_events", ["user_id"])
    op.create_index("ix_domain_events_event_type", "domain_events", ["event_type"])
    op.create_index("ix_domain_events_entity_id", "domain_events", ["entity_id"])


def downgrade() -> None:
    op.drop_index("ix_domain_events_entity_id", table_name="domain_events")
    op.drop_index("ix_domain_events_event_type", table_name="domain_events")
    op.drop_index("ix_domain_events_user_id", table_name="domain_events")
    op.drop_table("domain_events")

    op.drop_index("ix_focus_sessions_status", table_name="focus_sessions")
    op.drop_index("ix_focus_sessions_task_id", table_name="focus_sessions")
    op.drop_index("ix_focus_sessions_user_id", table_name="focus_sessions")
    op.drop_table("focus_sessions")

    op.drop_index("ix_calendar_events_external_event_id", table_name="calendar_events")
    op.drop_column("calendar_events", "source")
    op.drop_column("calendar_events", "external_event_id")

    op.drop_column("habit_logs", "quantity_value")
    op.drop_column("habit_logs", "status")

    op.drop_index("ix_habits_goal_id", table_name="habits")
    op.drop_constraint("fk_habits_goal_id", "habits", type_="foreignkey")
    op.drop_column("habits", "is_paused")
    op.drop_column("habits", "unit")
    op.drop_column("habits", "target_quantity")
    op.drop_column("habits", "scheduled_weekdays")
    op.drop_column("habits", "goal_id")

    op.drop_column("goals", "progress_mode")

    op.drop_index("ix_tasks_is_archived", table_name="tasks")
    op.drop_column("tasks", "is_archived")
    op.drop_column("tasks", "last_recurrence_at")
    op.drop_column("tasks", "checklist")
    op.drop_column("tasks", "actual_minutes")
    op.drop_column("tasks", "start_date")
