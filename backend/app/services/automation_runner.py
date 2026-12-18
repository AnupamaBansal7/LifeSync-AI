from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.automation import AutomationRule, AutomationTriggerLog, Notification
from app.models.calendar import DailyPlan
from app.models.productivity import Habit, HabitLog, Project, Task
from app.models.user import User
from app.services.planner_service import PlannerService
from app.services.shadow_execution_service import ShadowExecutionService


def _get_user_now(user: Optional[User]) -> Tuple[datetime, str]:
    tz_str = "UTC"
    try:
        if user is not None and user.preferences and user.preferences.timezone:
            tz_str = user.preferences.timezone
    except Exception:
        tz_str = "UTC"
    if tz_str.upper() == "UTC":
        return datetime.now(timezone.utc), "UTC"
    try:
        tz = ZoneInfo(tz_str)
        return datetime.now(tz), tz_str
    except Exception:
        return datetime.now(timezone.utc), "UTC"


def compute_next_run_at(rule: AutomationRule, user: Optional[User] = None) -> datetime:
    """Compute the next timezone-aware UTC timestamp when an automation should be evaluated."""
    user_now, _ = _get_user_now(user)
    cfg = rule.trigger_config or {}

    if rule.trigger_type == "schedule":
        interval_min = cfg.get("interval_minutes")
        if interval_min is not None:
            mins = max(1, int(interval_min))
            return datetime.now(timezone.utc) + timedelta(minutes=mins)

        time_str = str(cfg.get("time", "08:00"))
        try:
            hh, mm = map(int, time_str.split(":"))
        except Exception:
            hh, mm = 8, 0
        days = [str(d).lower()[:3] for d in cfg.get("days", ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])]
        for offset in range(0, 8):
            cand_date = user_now.date() + timedelta(days=offset)
            day_abbr = cand_date.strftime("%a").lower()[:3]
            if days and day_abbr not in days:
                continue
            cand_local = datetime.combine(cand_date, time(hour=hh, minute=mm), tzinfo=user_now.tzinfo)
            if cand_local > user_now:
                return cand_local.astimezone(timezone.utc)
        return datetime.now(timezone.utc) + timedelta(days=1)

    # Condition-driven triggers re-evaluate on a short responsive 15-minute cadence
    return datetime.now(timezone.utc) + timedelta(minutes=15)


def _evaluate_schedule_trigger(rule: AutomationRule, user_now: datetime) -> Tuple[bool, Dict[str, Any]]:
    cfg = rule.trigger_config or {}
    interval_min = cfg.get("interval_minutes")
    if interval_min is not None:
        mins = max(1, int(interval_min))
        if rule.last_triggered_at:
            elapsed = (datetime.now(timezone.utc) - rule.last_triggered_at).total_seconds()
            if elapsed < mins * 60:
                return False, {"reason": f"Waiting for {mins}m interval."}
        return True, {"interval_minutes": mins, "local_date": user_now.date().isoformat()}

    time_str = str(cfg.get("time", "08:00"))
    days = [str(d).lower()[:3] for d in cfg.get("days", ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])]
    day_abbr = user_now.strftime("%a").lower()[:3]

    if days and day_abbr not in days:
        return False, {"reason": f"Day {day_abbr} not in configured schedule {days}"}

    try:
        hh, mm = map(int, time_str.split(":"))
        scheduled_dt = datetime.combine(user_now.date(), time(hour=hh, minute=mm), tzinfo=user_now.tzinfo)
    except Exception:
        return False, {"reason": f"Invalid trigger time format '{time_str}'"}

    if user_now < scheduled_dt:
        return False, {"reason": f"Scheduled time {time_str} ({user_now.tzinfo}) has not been reached today."}

    if rule.last_triggered_at:
        last_local = rule.last_triggered_at.astimezone(user_now.tzinfo)
        if last_local >= scheduled_dt:
            return False, {"reason": "Already executed for today's scheduled window."}

    return True, {"scheduled_time": time_str, "local_date": user_now.date().isoformat()}


class AutomationRunnerService:
    """Evaluates triggers & conditions, acquires execution leases, and executes verified automation handlers."""

    @classmethod
    async def acquire_lease(
        cls,
        db: AsyncSession,
        rule_id: uuid.UUID,
        worker_id: str,
        ttl_seconds: int = 120,
    ) -> bool:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl_seconds)
        stmt = (
            update(AutomationRule)
            .where(
                AutomationRule.id == rule_id,
                or_(AutomationRule.lease_expires_at.is_(None), AutomationRule.lease_expires_at < now),
            )
            .values(lease_owner=worker_id, lease_expires_at=expires)
            .returning(AutomationRule.id)
        )
        res = await db.execute(stmt)
        await db.commit()
        return res.scalar_one_or_none() is not None

    @classmethod
    async def release_lease(cls, db: AsyncSession, rule_id: uuid.UUID, worker_id: str) -> None:
        await db.execute(
            update(AutomationRule)
            .where(AutomationRule.id == rule_id, AutomationRule.lease_owner == worker_id)
            .values(lease_owner=None, lease_expires_at=None)
        )
        await db.commit()

    @classmethod
    async def evaluate_conditions_filter(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
        conditions: Dict[str, Any],
        matching_tasks: List[Task],
    ) -> Tuple[bool, List[Task], str]:
        if not conditions:
            return True, matching_tasks, "No extra filters"

        filtered = list(matching_tasks)
        if conditions.get("priority"):
            filtered = [t for t in filtered if t.priority == conditions["priority"]]
        if conditions.get("project_id"):
            filtered = [t for t in filtered if str(t.project_id) == str(conditions["project_id"])]
        if conditions.get("goal_id"):
            filtered = [t for t in filtered if str(t.goal_id) == str(conditions["goal_id"])]

        if conditions.get("priority") or conditions.get("project_id") or conditions.get("goal_id"):
            if not filtered and matching_tasks:
                return False, [], "No matching items satisfy rule filter conditions."

        return True, filtered, "Conditions satisfied"

    @classmethod
    async def evaluate_rule_condition(
        cls,
        db: AsyncSession,
        user: Optional[User],
        user_id: uuid.UUID,
        rule: AutomationRule,
        force_manual: bool = False,
    ) -> Tuple[bool, Dict[str, Any]]:
        user_now, _ = _get_user_now(user)
        now_utc = datetime.now(timezone.utc)
        cfg = rule.trigger_config or {}
        conds = rule.conditions or {}

        if force_manual:
            return True, {"trigger_mode": "manual"}

        if rule.trigger_type == "schedule":
            return _evaluate_schedule_trigger(rule, user_now)

        if rule.trigger_type == "task_overdue":
            delay_hours = int(cfg.get("delay_hours", 0) or 0)
            cutoff = now_utc - timedelta(hours=delay_hours)
            res = await db.execute(
                select(Task).where(
                    Task.user_id == user_id,
                    Task.is_archived.is_(False),
                    Task.status.in_(["todo", "in_progress"]),
                    Task.due_date.is_not(None),
                    Task.due_date < cutoff,
                ).limit(20)
            )
            overdue = list(res.scalars().all())
            ok, filtered, msg = await cls.evaluate_conditions_filter(db, user_id, conds, overdue)
            if ok and filtered:
                return True, {"overdue_count": len(filtered), "tasks": [t.title for t in filtered[:5]]}
            return False, {"overdue_count": 0, "reason": msg if not ok else "No overdue tasks matching conditions"}

        if rule.trigger_type == "deadline_approaching":
            hours_before = int(cfg.get("hours_before", 24) or 24)
            horizon = now_utc + timedelta(hours=hours_before)
            res = await db.execute(
                select(Task).where(
                    Task.user_id == user_id,
                    Task.is_archived.is_(False),
                    Task.status.in_(["todo", "in_progress"]),
                    Task.due_date.is_not(None),
                    Task.due_date >= now_utc,
                    Task.due_date <= horizon,
                ).limit(20)
            )
            impending = list(res.scalars().all())
            ok, filtered, msg = await cls.evaluate_conditions_filter(db, user_id, conds, impending)
            if ok and filtered:
                return True, {"approaching_count": len(filtered), "tasks": [t.title for t in filtered[:5]]}
            return False, {"approaching_count": 0, "reason": msg if not ok else "No approaching deadlines"}

        if rule.trigger_type == "habit_missed":
            remind_time_str = str(cfg.get("remind_time", "19:00"))
            try:
                hh, mm = map(int, remind_time_str.split(":"))
                remind_dt = datetime.combine(user_now.date(), time(hour=hh, minute=mm), tzinfo=user_now.tzinfo)
                if user_now < remind_dt:
                    return False, {"reason": f"Waiting until reminder time {remind_time_str}."}
            except Exception:
                pass

            habits = list(
                (
                    await db.execute(
                        select(Habit).where(
                            Habit.user_id == user_id,
                            Habit.is_active.is_(True),
                            Habit.is_paused.is_(False),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not habits:
                return False, {"reason": "No active habits."}

            done_ids = set(
                (
                    await db.execute(
                        select(HabitLog.habit_id).where(
                            HabitLog.habit_id.in_([h.id for h in habits]),
                            HabitLog.log_date == user_now.date(),
                            HabitLog.completed.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            missed = [h.title for h in habits if h.id not in done_ids]
            if missed:
                return True, {"missed_count": len(missed), "habits": missed}
            return False, {"missed_count": 0, "reason": "All habits completed today"}

        return False, {"reason": f"Unsupported trigger_type '{rule.trigger_type}'"}

    @classmethod
    async def execute_rule(
        cls,
        db: AsyncSession,
        rule: AutomationRule,
        user: Optional[User] = None,
        manual: bool = False,
        dry_run: bool = False,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_utc = datetime.now(timezone.utc)
        user_now, tz_str = _get_user_now(user)
        user_id = rule.user_id

        # Check idempotency key deduplication on persisted trigger logs
        if idempotency_key and not dry_run:
            dup = (
                await db.execute(
                    select(AutomationTriggerLog).where(
                        AutomationTriggerLog.automation_rule_id == rule.id,
                        AutomationTriggerLog.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if dup:
                return {
                    "rule_id": str(rule.id),
                    "rule_name": rule.name,
                    "triggered": False,
                    "deduplicated": True,
                    "reason": "Already executed for idempotency window.",
                }

        should_run, cond_meta = await cls.evaluate_rule_condition(db, user, user_id, rule, force_manual=manual)
        if not should_run:
            return {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "triggered": False,
                "reason": cond_meta.get("reason", "Condition not met"),
                "dry_run": dry_run,
            }

        if dry_run:
            return {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "triggered": True,
                "dry_run": True,
                "autonomy_level": rule.autonomy_level,
                "projected_action": rule.action_type,
                "condition_context": cond_meta,
            }

        output: Dict[str, Any] = dict(cond_meta)
        action_status = "success"
        err_msg: Optional[str] = None

        try:
            # Level 1 = Suggest only (no direct entity mutation)
            if rule.autonomy_level == 1 and rule.action_type in ("generate_plan", "reschedule_suggest", "create_task"):
                db.add(
                    Notification(
                        user_id=user_id,
                        title=f"Suggestion ({rule.name})",
                        message=f"Trigger matched. Action '{rule.action_type}' held for manual confirmation (Autonomy Level 1).",
                        category="insight",
                        action_url="/automations",
                    )
                )
                output["autonomy_mode"] = "suggest_only"
            elif rule.action_type == "generate_plan":
                if user is None:
                    from sqlalchemy.orm import selectinload

                    user = (
                        await db.execute(
                            select(User)
                            .where(User.id == user_id)
                            .options(selectinload(User.profile), selectinload(User.preferences))
                        )
                    ).scalar_one_or_none()
                plan_data = await PlannerService.generate_plan(
                    db=db,
                    user=user,
                    start_date=user_now.date(),
                    horizon_days=1,
                    persist_daily_plan=True,
                )
                output["daily_plan_id"] = plan_data.get("plan_id")
                output["scheduled_blocks"] = len(plan_data.get("scheduled_blocks", []))
                db.add(
                    Notification(
                        user_id=user_id,
                        title=f"Daily Plan Created: {rule.name}",
                        message=plan_data.get("summary", "Daily plan prepared."),
                        category="insight",
                        action_url="/planner",
                    )
                )
            elif rule.action_type == "daily_review":
                all_tasks = list((await db.execute(select(Task).where(Task.user_id == user_id))).scalars().all())
                completed_today = [
                    t
                    for t in all_tasks
                    if t.status == "completed"
                    and t.completed_at
                    and t.completed_at.astimezone(user_now.tzinfo).date() == user_now.date()
                ]
                pending = [t for t in all_tasks if t.status in ("todo", "in_progress")]
                overdue = [t for t in pending if t.due_date and t.due_date < now_utc]
                summary = (
                    f"Completed today: {len(completed_today)} task(s). "
                    f"Remaining open: {len(pending)} ({len(overdue)} overdue)."
                )
                output["completed_today"] = len(completed_today)
                output["pending"] = len(pending)
                output["overdue"] = len(overdue)
                db.add(
                    Notification(
                        user_id=user_id,
                        title=f"Daily Review: {rule.name}",
                        message=summary,
                        category="insight",
                        action_url="/insights",
                    )
                )
            elif rule.action_type == "reschedule_suggest":
                overdue_tasks = list(
                    (
                        await db.execute(
                            select(Task).where(
                                Task.user_id == user_id,
                                Task.status.in_(["todo", "in_progress"]),
                                Task.due_date.is_not(None),
                                Task.due_date < now_utc,
                            ).limit(5)
                        )
                    )
                    .scalars()
                    .all()
                )
                if overdue_tasks:
                    tomorrow_block_start = datetime.combine(
                        user_now.date() + timedelta(days=1), time(hour=10, minute=0), tzinfo=timezone.utc
                    )
                    proposed = [
                        {
                            "tool_name": "create_calendar_block",
                            "args": {
                                "title": f"Catch-up: {t.title[:80]}",
                                "start_time": (tomorrow_block_start + timedelta(hours=idx)).isoformat(),
                                "end_time": (tomorrow_block_start + timedelta(hours=idx + 1)).isoformat(),
                                "task_id": str(t.id),
                            },
                        }
                        for idx, t in enumerate(overdue_tasks[:3])
                    ]
                    plan_dict = await ShadowExecutionService.simulate_plan(
                        db=db,
                        user_id=user_id,
                        intent_summary=f"Automation proposal ({rule.name}): Reschedule {len(proposed)} overdue task(s)",
                        proposed_tool_calls=proposed,
                        auto_approve_if_safe=False,
                    )
                    output["transaction_plan_id"] = plan_dict["id"]
                    output["proposed_steps"] = len(proposed)
                    action_status = "awaiting_approval"
                    db.add(
                        Notification(
                            user_id=user_id,
                            title=f"Approval Needed: {rule.name}",
                            message=f"Prepared reschedule proposal for {len(proposed)} overdue task(s).",
                            category="agent_approval",
                            action_url="/today",
                        )
                    )
                else:
                    output["message"] = "No overdue tasks found to reschedule."
            elif rule.action_type == "create_task":
                task_title = (rule.action_config or {}).get("title") or f"Follow-up from {rule.name}"
                if rule.autonomy_level >= 3 or rule.requires_approval:
                    plan_dict = await ShadowExecutionService.simulate_plan(
                        db=db,
                        user_id=user_id,
                        intent_summary=f"Automation task ({rule.name}): {task_title}",
                        proposed_tool_calls=[
                            {"tool_name": "create_task", "args": {"title": task_title, "priority": "medium"}}
                        ],
                        auto_approve_if_safe=False,
                    )
                    output["transaction_plan_id"] = plan_dict["id"]
                    action_status = "awaiting_approval"
                else:
                    t = Task(user_id=user_id, title=task_title[:255], priority="medium", created_by_agent=f"automation:{rule.name}")
                    db.add(t)
                    await db.flush()
                    output["created_task_id"] = str(t.id)
            else:
                msg = (rule.action_config or {}).get("message") or f"Triggered rule '{rule.name}'."
                if cond_meta.get("tasks"):
                    msg = f"{msg} Affected: {', '.join(cond_meta['tasks'][:3])}"
                elif cond_meta.get("habits"):
                    msg = f"{msg} Pending habits: {', '.join(cond_meta['habits'][:3])}"
                db.add(
                    Notification(
                        user_id=user_id,
                        title=rule.name,
                        message=msg,
                        category="reminder",
                        action_url="/today",
                    )
                )
                output["notified"] = True

            rule.last_triggered_at = now_utc
            rule.retry_count = 0
            rule.next_run_at = compute_next_run_at(rule, user)

        except Exception as exc:
            err_msg = str(exc)
            rule.retry_count = int(rule.retry_count or 0) + 1
            if rule.retry_count >= int(rule.max_retries or 3):
                action_status = "dead_letter"
                rule.next_run_at = None
            else:
                action_status = "failed"
                backoff_minutes = min(60, 2 ** rule.retry_count)
                rule.next_run_at = now_utc + timedelta(minutes=backoff_minutes)
            output["error"] = err_msg
            output["retry_count"] = rule.retry_count

        db.add(
            AutomationTriggerLog(
                automation_rule_id=rule.id,
                user_id=user_id,
                trigger_event="manual" if manual else rule.trigger_type,
                status=action_status,
                idempotency_key=idempotency_key,
                attempt=max(1, int(rule.retry_count or 1)),
                error_message=err_msg,
                output_summary=output,
                executed_at=now_utc,
            )
        )
        await db.commit()

        return {
            "rule_id": str(rule.id),
            "rule_name": rule.name,
            "triggered": True,
            "trigger_type": rule.trigger_type,
            "action_type": rule.action_type,
            "status": action_status,
            "output": output,
            "next_run_at": rule.next_run_at.isoformat() if rule.next_run_at else None,
            "executed_at": now_utc.isoformat(),
        }

    @classmethod
    async def evaluate_user_automations(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
        user: Optional[User] = None,
    ) -> List[Dict[str, Any]]:
        if user is None:
            from sqlalchemy.orm import selectinload

            user = (
                await db.execute(
                    select(User)
                    .where(User.id == user_id)
                    .options(selectinload(User.profile), selectinload(User.preferences))
                )
            ).scalar_one_or_none()

        rules = list(
            (
                await db.execute(
                    select(AutomationRule).where(
                        AutomationRule.user_id == user_id,
                        AutomationRule.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )

        results = []
        worker_id = f"user-eval-{uuid.uuid4().hex[:8]}"
        for rule in rules:
            locked = await cls.acquire_lease(db, rule.id, worker_id)
            if not locked:
                continue
            try:
                res = await cls.execute_rule(db, rule, user=user, manual=False)
                if res.get("triggered"):
                    results.append(res)
            finally:
                await cls.release_lease(db, rule.id, worker_id)
        return results
