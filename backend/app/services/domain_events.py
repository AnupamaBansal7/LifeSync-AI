import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.focus import DomainEvent
from app.models.productivity import Goal, Project, Task


def _next_recurrence_due(current_due: datetime, rule: str) -> Optional[datetime]:
    r = (rule or "").strip().lower()
    if r == "daily" or "freq=daily" in r:
        return current_due + timedelta(days=1)
    if r == "weekdays" or "byday=mo,tu,we,th,fr" in r:
        nxt = current_due + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        return nxt
    if r == "weekly" or "freq=weekly" in r:
        return current_due + timedelta(days=7)
    if r == "monthly" or "freq=monthly" in r:
        return current_due + timedelta(days=30)
    return None


class DomainEventBus:
    """Transactional cross-module domain event log with idempotent cascades and loop guards."""

    @classmethod
    async def recompute_goal_progress(cls, db: AsyncSession, goal_id: uuid.UUID) -> Optional[float]:
        res = await db.execute(
            select(Goal).where(Goal.id == goal_id).options(selectinload(Goal.milestones))
        )
        goal = res.scalar_one_or_none()
        if not goal or goal.progress_mode == "manual":
            return goal.progress_percent if goal else None

        ms_total = len(goal.milestones)
        ms_done = sum(1 for m in goal.milestones if m.is_completed)

        t_res = await db.execute(
            select(Task).where(
                Task.goal_id == goal.id,
                Task.is_archived.is_(False),
                Task.status != "cancelled",
            )
        )
        tasks = list(t_res.scalars().all())
        t_total = len(tasks)
        t_done = sum(1 for t in tasks if t.status == "completed")

        total_units = ms_total + t_total
        if total_units == 0:
            return goal.progress_percent

        done_units = ms_done + t_done
        goal.progress_percent = round((done_units / total_units) * 100.0, 1)
        if goal.progress_percent >= 100.0:
            goal.status = "completed"
        elif goal.status == "completed" and goal.progress_percent < 100.0:
            goal.status = "active"
        return goal.progress_percent

    @classmethod
    async def emit(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
        event_type: str,
        entity_type: str,
        entity_id: uuid.UUID,
        payload: Optional[Dict[str, Any]] = None,
        seen_chain: Optional[Set[str]] = None,
    ) -> DomainEvent:
        seen = set(seen_chain or set())
        dedup_key = f"{event_type}:{entity_id}"
        ev = DomainEvent(
            user_id=user_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload or {},
            status="processed",
        )
        db.add(ev)
        if dedup_key in seen:
            return ev
        seen.add(dedup_key)

        data = payload or {}
        if event_type in ("task.completed", "task.updated", "task.created", "milestone.completed"):
            goal_id = data.get("goal_id")
            if goal_id:
                try:
                    g_uuid = goal_id if isinstance(goal_id, uuid.UUID) else uuid.UUID(str(goal_id))
                    new_prog = await cls.recompute_goal_progress(db, g_uuid)
                    if new_prog is not None and f"goal.progress_updated:{g_uuid}" not in seen:
                        await cls.emit(
                            db,
                            user_id,
                            "goal.progress_updated",
                            "goal",
                            g_uuid,
                            {"progress_percent": new_prog},
                            seen_chain=seen,
                        )
                except ValueError:
                    pass

            project_id = data.get("project_id")
            if project_id:
                try:
                    p_uuid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
                    if f"project.updated:{p_uuid}" not in seen:
                        await cls.emit(
                            db,
                            user_id,
                            "project.updated",
                            "project",
                            p_uuid,
                            {"trigger_event": event_type},
                            seen_chain=seen,
                        )
                except ValueError:
                    pass

        if event_type == "task.completed":
            t_res = await db.execute(select(Task).where(Task.id == entity_id, Task.user_id == user_id))
            task = t_res.scalar_one_or_none()
            if task and task.recurrence_rule and task.last_recurrence_at is None:
                base_due = task.due_date or datetime.now(timezone.utc)
                next_due = _next_recurrence_due(base_due, task.recurrence_rule)
                if next_due is not None:
                    # Mark recurrence generated on completed instance so repeated completions stay idempotent
                    task.last_recurrence_at = datetime.now(timezone.utc)
                    dup_res = await db.execute(
                        select(Task).where(
                            Task.user_id == user_id,
                            Task.title == task.title,
                            Task.due_date == next_due,
                            Task.status != "completed",
                        )
                    )
                    if not dup_res.scalar_one_or_none():
                        db.add(
                            Task(
                                user_id=user_id,
                                project_id=task.project_id,
                                goal_id=task.goal_id,
                                title=task.title,
                                description=task.description,
                                role_context=task.role_context,
                                category=task.category,
                                tags=list(task.tags or []),
                                priority=task.priority,
                                status="todo",
                                start_date=task.start_date,
                                due_date=next_due,
                                estimated_minutes=task.estimated_minutes,
                                recurrence_rule=task.recurrence_rule,
                            )
                        )
        return ev
