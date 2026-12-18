import logging
import socket
from datetime import datetime, timezone
from urllib.parse import urlparse

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.automation import AutomationRule, Notification
from app.models.productivity import Habit, HabitLog, Task
from app.models.user import User
from app.services.automation_runner import AutomationRunnerService

logger = logging.getLogger(__name__)


async def check_approaching_deadlines(ctx: dict | None = None) -> int:
    """Proactive check for overdue or nearly due tasks generating alerts cleanly."""
    from datetime import timedelta

    logger.info("Running check_approaching_deadlines task...")
    now = datetime.now(timezone.utc)
    threshold = now + timedelta(hours=24)
    alerts_created = 0

    async with AsyncSessionLocal() as db:
        stmt = select(Task).where(
            Task.status.in_(["todo", "in_progress"]),
            Task.due_date.is_not(None),
            Task.due_date <= threshold,
            Task.is_archived.is_(False),
        )
        res = await db.execute(stmt)
        tasks = res.scalars().all()

        for task in tasks:
            existing = await db.execute(
                select(Notification).where(
                    Notification.user_id == task.user_id,
                    Notification.category == "deadline",
                    Notification.title == f"Deadline Alert: {task.title}",
                    Notification.is_read.is_(False),
                )
            )
            if existing.scalar_one_or_none():
                continue

            is_overdue = task.due_date < now
            db.add(
                Notification(
                    user_id=task.user_id,
                    title=f"Deadline Alert: {task.title}",
                    message=f"Task '{task.title}' is {'OVERDUE' if is_overdue else 'due within 24 hours'}.",
                    category="deadline",
                    action_url="/tasks",
                )
            )
            alerts_created += 1

        if alerts_created > 0:
            await db.commit()

    logger.info("Checked deadlines. Alerts created: %d", alerts_created)
    return alerts_created


async def check_habit_streaks(ctx: dict | None = None) -> int:
    """Daily reminder for active habits awaiting check-in."""
    logger.info("Running check_habit_streaks...")
    today = datetime.now(timezone.utc).date()
    nudges_created = 0

    async with AsyncSessionLocal() as db:
        users = (await db.execute(select(User).where(User.is_active.is_(True)))).scalars().all()
        for u in users:
            habits_res = await db.execute(
                select(Habit).where(Habit.user_id == u.id, Habit.is_active.is_(True), Habit.is_paused.is_(False))
            )
            habits = habits_res.scalars().all()
            if not habits:
                continue

            h_ids = [h.id for h in habits]
            logged_res = await db.execute(
                select(HabitLog.habit_id).where(
                    HabitLog.habit_id.in_(h_ids),
                    HabitLog.log_date == today,
                    HabitLog.completed.is_(True),
                )
            )
            logged_ids = set(logged_res.scalars().all())
            pending = [h for h in habits if h.id not in logged_ids]

            if pending:
                db.add(
                    Notification(
                        user_id=u.id,
                        title="Habit Streak Protection",
                        message=f"You have {len(pending)} pending habits today. Keep your streak alive on '{pending[0].title}'!",
                        category="reminder",
                        action_url="/habits",
                    )
                )
                nudges_created += 1

        if nudges_created > 0:
            await db.commit()

    logger.info("Checked habit streaks. Nudges created: %d", nudges_created)
    return nudges_created


async def run_scheduled_automations(ctx: dict | None = None) -> int:
    """ARQ persistent scheduler worker executing due active AutomationRules with concurrency leases."""
    now = datetime.now(timezone.utc)
    worker_id = f"arq-{socket.gethostname()}"
    triggered_count = 0

    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(AutomationRule).where(
                AutomationRule.is_active.is_(True),
                or_(AutomationRule.next_run_at.is_(None), AutomationRule.next_run_at <= now),
            )
        )
        rules = list(res.scalars().all())

        for rule in rules:
            acquired = await AutomationRunnerService.acquire_lease(db, rule.id, worker_id)
            if not acquired:
                continue
            try:
                user = (
                    await db.execute(
                        select(User)
                        .where(User.id == rule.user_id)
                        .options(selectinload(User.profile), selectinload(User.preferences))
                    )
                ).scalar_one_or_none()
                bucket = now.strftime("%Y%m%d%H%M")
                result = await AutomationRunnerService.execute_rule(
                    db,
                    rule,
                    user=user,
                    manual=False,
                    idempotency_key=f"{rule.id}:{bucket}",
                )
                if result.get("triggered"):
                    triggered_count += 1
            finally:
                await AutomationRunnerService.release_lease(db, rule.id, worker_id)

    logger.info("Scheduled automations evaluated. Triggered: %d", triggered_count)
    return triggered_count


def _redis_settings_from_url(url: str) -> RedisSettings:
    parsed = urlparse(url or "redis://localhost:6379/0")
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=int((parsed.path or "/0").lstrip("/") or "0"),
        password=parsed.password,
    )


class WorkerSettings:
    """Production ARQ Worker + Persistent Cron Scheduler configuration."""

    functions = [check_approaching_deadlines, check_habit_streaks, run_scheduled_automations]
    cron_jobs = [
        cron(run_scheduled_automations, second=0),
        cron(check_approaching_deadlines, minute={0, 30}, second=15),
        cron(check_habit_streaks, hour=19, minute=0, second=0),
    ]
    redis_settings = _redis_settings_from_url(getattr(settings, "REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = 10
    job_timeout = 300
