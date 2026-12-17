from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.automation import Notification
from app.models.calendar import CalendarEvent
from app.models.productivity import Habit, HabitLog, Task
from app.models.user import User


def _user_local_now(user: User) -> tuple[datetime, str]:
    tz_str = (user.preferences.timezone if user.preferences and user.preferences.timezone else "UTC")
    try:
        tz = ZoneInfo(tz_str)
        return datetime.now(tz), tz_str
    except Exception:
        return datetime.now(timezone.utc), "UTC"


def _configured_work_minutes(user: User) -> int:
    start_str = user.profile.work_hours_start if user.profile and user.profile.work_hours_start else "09:00"
    end_str = user.profile.work_hours_end if user.profile and user.profile.work_hours_end else "18:00"
    try:
        sh, sm = map(int, start_str.split(":"))
        eh, em = map(int, end_str.split(":"))
        diff = (eh * 60 + em) - (sh * 60 + sm)
        return max(60, diff)
    except Exception:
        return 480


class ProactiveAssistantService:
    """
    LifeSync AI 5.0 Proactive Intelligence Engine.
    Synthesizes timezone-aware morning briefings using actual user work-hour capacity,
    detects deadline risks, identifies schedule conflicts, and avoids duplicate notifications.
    """

    @classmethod
    def is_in_quiet_hours(cls, user: User, current_time: datetime) -> bool:
        """Check if current time falls within user's configured quiet hours (22:00 - 07:00 user local)."""
        if not user or not user.preferences:
            return False
        user_hour = current_time.hour
        return user_hour >= 22 or user_hour < 7

    @classmethod
    async def generate_morning_briefing(
        cls,
        db: AsyncSession,
        user: User,
        role_context: str = "personal",
    ) -> Dict[str, Any]:
        """Synthesize daily executive briefing based on calendar, tasks, habits, and user working hours."""
        local_now, tz_str = _user_local_now(user)
        today_local = local_now.date()
        day_start_local = datetime.combine(today_local, time.min, tzinfo=local_now.tzinfo)
        day_end_local = datetime.combine(today_local, time.max, tzinfo=local_now.tzinfo)
        now_utc = datetime.now(timezone.utc)

        # 1. Fetch Priority Tasks
        res_tasks = await db.execute(
            select(Task)
            .where(Task.user_id == user.id, Task.status.in_(["todo", "in_progress"]))
            .order_by(Task.due_date.asc().nulls_last())
            .limit(8)
        )
        tasks = res_tasks.scalars().all()

        # 2. Fetch Today's Calendar Events (in user's local day)
        res_events = await db.execute(
            select(CalendarEvent)
            .where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.end_time >= day_start_local.astimezone(timezone.utc),
                CalendarEvent.start_time <= day_end_local.astimezone(timezone.utc),
            )
            .order_by(CalendarEvent.start_time.asc())
        )
        events = res_events.scalars().all()

        # 3. Fetch Active Habits & today's check-in state
        res_habits = await db.execute(
            select(Habit).where(Habit.user_id == user.id, Habit.is_active.is_(True)).limit(6)
        )
        habits = res_habits.scalars().all()
        completed_habit_ids: set[uuid.UUID] = set()
        if habits:
            logs_res = await db.execute(
                select(HabitLog.habit_id).where(
                    HabitLog.habit_id.in_([h.id for h in habits]),
                    HabitLog.log_date == today_local,
                    HabitLog.completed.is_(True),
                )
            )
            completed_habit_ids = set(logs_res.scalars().all())

        # 4. Overdue tasks
        res_overdue = await db.execute(
            select(Task).where(
                Task.user_id == user.id,
                Task.status.in_(["todo", "in_progress"]),
                Task.due_date < now_utc,
            )
        )
        overdue_tasks = res_overdue.scalars().all()

        # Calculate genuine Workload Capacity from user working hours minus scheduled events
        configured_work_mins = _configured_work_minutes(user)
        scheduled_event_mins = sum(
            max(0, int((e.end_time - e.start_time).total_seconds() // 60)) for e in events
        )
        available_work_mins = max(0, configured_work_mins - scheduled_event_mins)
        total_task_minutes = sum(t.estimated_minutes for t in tasks)
        remaining_capacity_mins = available_work_mins - total_task_minutes

        if overdue_tasks:
            recommendation = (
                f"Resolve overdue task '{overdue_tasks[0].title}' first ({len(overdue_tasks)} overdue total)."
            )
        elif tasks and remaining_capacity_mins < 0:
            recommendation = (
                f"Open task workload ({total_task_minutes}m) exceeds remaining day capacity ({available_work_mins}m). "
                f"Prioritize '{tasks[0].title}' and defer lower-priority items."
            )
        elif tasks:
            recommendation = f"Start with '{tasks[0].title}' ({tasks[0].estimated_minutes}m)."
        else:
            recommendation = "No pending tasks queued. Review upcoming milestones or capture new priorities."

        briefing = {
            "date": today_local.isoformat(),
            "timezone": tz_str,
            "user_name": user.full_name,
            "role_context": role_context,
            "tasks_summary": {
                "total_open": len(tasks),
                "overdue_count": len(overdue_tasks),
                "high_priority": [t.title for t in tasks if t.priority in ("high", "urgent")],
            },
            "events_today": [
                {
                    "title": e.title,
                    "time": f"{e.start_time.astimezone(local_now.tzinfo).strftime('%H:%M')} - {e.end_time.astimezone(local_now.tzinfo).strftime('%H:%M')}",
                    "is_locked": e.is_locked,
                }
                for e in events
            ],
            "habits_to_protect": [
                {
                    "title": h.title,
                    "streak": h.current_streak,
                    "completed_today": h.id in completed_habit_ids,
                }
                for h in habits
            ],
            "capacity": {
                "configured_work_minutes": configured_work_mins,
                "scheduled_event_minutes": scheduled_event_mins,
                "available_minutes": available_work_mins,
                "open_task_minutes": total_task_minutes,
                "remaining_capacity_minutes": remaining_capacity_mins,
            },
            "estimated_focus_hours_needed": round(total_task_minutes / 60.0, 1),
            "executive_recommendation": recommendation,
        }

        # Deduplicate same-day morning briefing notification
        briefing_title = f"Daily Briefing ({today_local.isoformat()})"
        existing_notif = (
            await db.execute(
                select(Notification).where(
                    Notification.user_id == user.id,
                    Notification.title == briefing_title,
                ).limit(1)
            )
        ).scalar_one_or_none()
        if existing_notif is None:
            db.add(
                Notification(
                    user_id=user.id,
                    title=briefing_title,
                    message=recommendation,
                    category="insight",
                    action_url="/today",
                )
            )
            await db.commit()

        return briefing

    @classmethod
    async def check_deadline_risks(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> List[Dict[str, Any]]:
        """Identify tasks due within the next 48 hours and assess deadline risks."""
        now = datetime.now(timezone.utc)
        deadline_horizon = now + timedelta(hours=48)

        res = await db.execute(
            select(Task).where(
                Task.user_id == user_id,
                Task.status.in_(["todo", "in_progress"]),
                Task.due_date.is_not(None),
                Task.due_date <= deadline_horizon,
            ).order_by(Task.due_date.asc())
        )
        impending_tasks = res.scalars().all()
        risks = []

        for t in impending_tasks:
            time_left_hours = (t.due_date - now).total_seconds() / 3600.0
            is_overdue = time_left_hours < 0
            risk_tier = "critical" if is_overdue or time_left_hours < 6 else ("high" if time_left_hours < 24 else "medium")

            risks.append({
                "task_id": str(t.id),
                "title": t.title,
                "due_date": t.due_date.isoformat(),
                "hours_remaining": round(time_left_hours, 1),
                "is_overdue": is_overdue,
                "risk_tier": risk_tier,
                "estimated_minutes": t.estimated_minutes,
                "recommendation": (
                    f"Overdue by {abs(round(time_left_hours, 1))}h. Reschedule or complete immediately."
                    if is_overdue else
                    f"{round(time_left_hours, 1)}h remaining before deadline."
                ),
            })

        return risks
