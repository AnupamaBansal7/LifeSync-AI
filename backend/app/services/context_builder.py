import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.ai_system import KnowledgeDocument, Memory
from app.models.calendar import CalendarEvent
from app.models.productivity import Goal, Habit, Project, Task
from app.models.reviews import WeeklyReview
from app.models.user import User


class CrossDomainContextBuilder:
    """Unified relational PostgreSQL context assembler for page-aware and goal-aware AI intelligence."""

    @classmethod
    async def build_project_context(cls, db: AsyncSession, user: User, project_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        proj = (
            await db.execute(select(Project).where(Project.id == project_id, Project.user_id == user.id))
        ).scalar_one_or_none()
        if not proj:
            return None

        tasks = list(
            (await db.execute(select(Task).where(Task.project_id == proj.id, Task.user_id == user.id, Task.is_archived.is_(False))))
            .scalars()
            .all()
        )
        incomplete_ids = {t.id for t in tasks if t.status in ("todo", "in_progress", "blocked")}
        goals = list(
            (await db.execute(select(Goal).where(Goal.project_id == proj.id, Goal.user_id == user.id).options(selectinload(Goal.milestones))))
            .scalars()
            .all()
        )
        docs = list(
            (await db.execute(select(KnowledgeDocument).where(KnowledgeDocument.project_id == proj.id, KnowledgeDocument.user_id == user.id).limit(10)))
            .scalars()
            .all()
        )
        blocked = [
            {"id": str(t.id), "title": t.title}
            for t in tasks
            if t.status == "blocked" or (t.depends_on_id and t.depends_on_id in incomplete_ids)
        ]
        upcoming = [
            {"id": str(t.id), "title": t.title, "due_date": t.due_date.isoformat()}
            for t in tasks
            if t.due_date and t.status != "completed"
        ][:5]

        return {
            "scope": "project",
            "project": {"id": str(proj.id), "name": proj.name, "description": proj.description, "status": proj.status},
            "related_goals": [{"id": str(g.id), "title": g.title, "progress_percent": g.progress_percent} for g in goals],
            "tasks_summary": {
                "total": len(tasks),
                "completed": sum(1 for t in tasks if t.status == "completed"),
                "blocked": blocked,
                "upcoming_deadlines": upcoming,
            },
            "decisions": proj.decisions[-5:] if proj.decisions else [],
            "documents": [{"id": str(d.id), "title": d.title} for d in docs],
        }

    @classmethod
    async def build_goal_context(cls, db: AsyncSession, user: User, goal_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        goal = (
            await db.execute(select(Goal).where(Goal.id == goal_id, Goal.user_id == user.id).options(selectinload(Goal.milestones)))
        ).scalar_one_or_none()
        if not goal:
            return None

        tasks = list(
            (await db.execute(select(Task).where(Task.goal_id == goal.id, Task.user_id == user.id, Task.is_archived.is_(False))))
            .scalars()
            .all()
        )
        habits = list((await db.execute(select(Habit).where(Habit.goal_id == goal.id, Habit.user_id == user.id))).scalars().all())
        project = None
        if goal.project_id:
            project = (await db.execute(select(Project).where(Project.id == goal.project_id, Project.user_id == user.id))).scalar_one_or_none()
        latest_review = (
            await db.execute(select(WeeklyReview).where(WeeklyReview.user_id == user.id).order_by(WeeklyReview.week_start.desc()).limit(1))
        ).scalar_one_or_none()

        today = datetime.now(timezone.utc).date()
        delayed_ms = [m.title for m in goal.milestones if not m.is_completed and m.target_date and m.target_date < today]

        return {
            "scope": "goal",
            "goal": {
                "id": str(goal.id),
                "title": goal.title,
                "progress_percent": goal.progress_percent,
                "target_date": goal.target_date.isoformat() if goal.target_date else None,
            },
            "linked_project": {"id": str(project.id), "name": project.name} if project else None,
            "milestones": [{"id": str(m.id), "title": m.title, "is_completed": m.is_completed} for m in goal.milestones],
            "supporting_habits": [{"id": str(h.id), "title": h.title, "current_streak": h.current_streak} for h in habits],
            "tasks_count": len(tasks),
            "completed_tasks_count": sum(1 for t in tasks if t.status == "completed"),
            "risks": delayed_ms,
            "has_recent_review": latest_review is not None,
        }

    @classmethod
    async def build_daily_planning_context(cls, db: AsyncSession, user: User) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        goals = list((await db.execute(select(Goal).where(Goal.user_id == user.id, Goal.status == "active"))).scalars().all())
        tasks = list(
            (await db.execute(select(Task).where(Task.user_id == user.id, Task.is_archived.is_(False), Task.status.in_(["todo", "in_progress", "blocked"]))))
            .scalars()
            .all()
        )
        events = list(
            (await db.execute(select(CalendarEvent).where(CalendarEvent.user_id == user.id, CalendarEvent.end_time >= now, CalendarEvent.start_time <= now + timedelta(days=1))))
            .scalars()
            .all()
        )
        habits = list((await db.execute(select(Habit).where(Habit.user_id == user.id, Habit.is_active.is_(True), Habit.is_paused.is_(False)))).scalars().all())
        return {
            "scope": "daily",
            "active_goals_count": len(goals),
            "open_tasks_count": len(tasks),
            "upcoming_24h_events_count": len(events),
            "active_habits_count": len(habits),
            "work_hours": {
                "start": user.profile.work_hours_start if user.profile else "09:00",
                "end": user.profile.work_hours_end if user.profile else "17:00",
            },
        }
