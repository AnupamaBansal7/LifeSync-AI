from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.automation import AutomationRule, AutomationTriggerLog, Notification
from app.models.calendar import CalendarEvent, DailyPlan
from app.models.productivity import Habit, HabitLog, Task
from app.models.user import User
from app.services.shadow_execution_service import ShadowExecutionService


def _get_user_now(user: Optional[User]) -> Tuple[datetime, str]:
    tz_str = user.preferences.timezone if user and user.preferences and user.preferences.timezone else "UTC"
    try:
        tz = ZoneInfo(tz_str)
        return datetime.now(tz), tz_str
    except Exception:
        return datetime.now(timezone.utc), "UTC"


def _evaluate_schedule_trigger(rule: AutomationRule, user_now: datetime) -> Tuple[bool, Dict[str, Any]]:
    """
    Evaluate scheduled time & weekday constraints in the user's local timezone.
    Prevents duplicate firing on the same calendar date once the scheduled time passes.
    """
    cfg = rule.trigger_config or {}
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
    """Evaluates real conditions/schedules and executes verified automation handlers."""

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
                    Task.status.in_(["todo", "in_progress"]),
                    Task.due_date.is_not(None),
                    Task.due_date < cutoff,
                ).limit(10)
            )
            overdue = list(res.scalars().all())
            if overdue:
                return True, {"overdue_count": len(overdue), "tasks": [t.title for t in overdue]}
            return False, {"overdue_count": 0}

        if rule.trigger_type == "deadline_approaching":
            hours_before = int(cfg.get("hours_before", 24) or 24)
            horizon = now_utc + timedelta(hours=hours_before)
            res = await db.execute(
                select(Task).where(
                    Task.user_id == user_id,
                    Task.status.in_(["todo", "in_progress"]),
                    Task.due_date.is_not(None),
                    Task.due_date >= now_utc,
                    Task.due_date <= horizon,
                ).limit(10)
            )
            impending = list(res.scalars().all())
            if impending:
                return True, {"approaching_count": len(impending), "tasks": [t.title for t in impending]}
            return False, {"approaching_count": 0}

        if rule.trigger_type == "habit_missed":
            remind_time_str = str(cfg.get("remind_time", "19:00"))
            try:
                hh, mm = map(int, remind_time_str.split(":"))
                remind_dt = datetime.combine(user_now.date(), time(hour=hh, minute=mm), tzinfo=user_now.tzinfo)
                if user_now < remind_dt:
                    return False, {"reason": f"Waiting until reminder time {remind_time_str}."}
            except Exception:
                pass

            habits = list((await db.execute(
                select(Habit).where(Habit.user_id == user_id, Habit.is_active.is_(True))
            )).scalars().all())
            if not habits:
                return False, {"reason": "No active habits."}

            done_ids = set((await db.execute(
                select(HabitLog.habit_id).where(
                    HabitLog.habit_id.in_([h.id for h in habits]),
                    HabitLog.log_date == user_now.date(),
                    HabitLog.completed.is_(True),
                )
            )).scalars().all())
            missed = [h.title for h in habits if h.id not in done_ids]
            if missed:
                return True, {"missed_count": len(missed), "habits": missed}
            return False, {"missed_count": 0}

        return False, {"reason": f"Unsupported trigger_type '{rule.trigger_type}'"}

    @classmethod
    async def execute_rule(
        cls,
        db: AsyncSession,
        rule: AutomationRule,
        user: Optional[User] = None,
        manual: bool = False,
    ) -> Dict[str, Any]:
        """Execute a single automation rule's real handler and record AutomationTriggerLog."""
        now_utc = datetime.now(timezone.utc)
        user_now, tz_str = _get_user_now(user)
        user_id = rule.user_id

        should_run, cond_meta = await cls.evaluate_rule_condition(db, user, user_id, rule, force_manual=manual)
        if not should_run:
            return {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "triggered": False,
                "reason": cond_meta.get("reason", "Condition not met"),
            }

        output: Dict[str, Any] = dict(cond_meta)
        action_status = "success"

        try:
            if rule.action_type == "generate_plan":
                # Persist a genuine DailyPlan synthesized from real user tasks & existing calendar events
                tasks = list((await db.execute(
                    select(Task)
                    .where(Task.user_id == user_id, Task.status.in_(["todo", "in_progress"]))
                    .order_by(Task.due_date.asc().nulls_last())
                    .limit(6)
                )).scalars().all())
                blocks = []
                cursor_hour = 9
                for t in tasks:
                    dur_mins = max(15, min(t.estimated_minutes, 180))
                    start_dt = datetime.combine(user_now.date(), time(hour=min(cursor_hour, 20), minute=0), tzinfo=user_now.tzinfo)
                    end_dt = start_dt + timedelta(minutes=dur_mins)
                    blocks.append({
                        "task_id": str(t.id),
                        "title": t.title,
                        "priority": t.priority,
                        "start": start_dt.strftime("%H:%M"),
                        "end": end_dt.strftime("%H:%M"),
                        "minutes": dur_mins,
                    })
                    cursor_hour = min(21, cursor_hour + max(1, (dur_mins + 45) // 60))

                plan = DailyPlan(
                    user_id=user_id,
                    plan_date=user_now.date(),
                    summary=f"Scheduled {len(blocks)} task block(s) for {user_now.date().isoformat()} ({tz_str}).",
                    schedule_blocks=blocks,
                    ai_insights={"generated_by": f"automation:{rule.id}", "task_count": len(tasks)},
                    status="active",
                )
                db.add(plan)
                await db.flush()
                output["daily_plan_id"] = str(plan.id)
                output["scheduled_blocks"] = len(blocks)

                db.add(Notification(
                    user_id=user_id,
                    title=f"Daily Plan Created: {rule.name}",
                    message=plan.summary,
                    category="insight",
                    action_url="/planner",
                ))

            elif rule.action_type == "daily_review":
                all_tasks = list((await db.execute(select(Task).where(Task.user_id == user_id))).scalars().all())
                completed_today = [
                    t for t in all_tasks
                    if t.status == "completed" and t.completed_at and t.completed_at.astimezone(user_now.tzinfo).date() == user_now.date()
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

                db.add(Notification(
                    user_id=user_id,
                    title=f"Daily Review: {rule.name}",
                    message=summary,
                    category="insight",
                    action_url="/tasks",
                ))

            elif rule.action_type == "reschedule_suggest":
                overdue_tasks = list((await db.execute(
                    select(Task).where(
                        Task.user_id == user_id,
                        Task.status.in_(["todo", "in_progress"]),
                        Task.due_date.is_not(None),
                        Task.due_date < now_utc,
                    ).limit(5)
                )).scalars().all())
                if overdue_tasks:
                    tomorrow_block_start = datetime.combine(user_now.date() + timedelta(days=1), time(hour=10, minute=0), tzinfo=timezone.utc)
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
                    db.add(Notification(
                        user_id=user_id,
                        title=f"Approval Needed: {rule.name}",
                        message=f"Prepared reschedule proposal for {len(proposed)} overdue task(s).",
                        category="agent_approval",
                        action_url="/today",
                    ))
                else:
                    output["message"] = "No overdue tasks found to reschedule."

            else:
                msg = (rule.action_config or {}).get("message") or f"Triggered rule '{rule.name}'."
                if cond_meta.get("tasks"):
                    msg = f"{msg} Affected: {', '.join(cond_meta['tasks'][:3])}"
                elif cond_meta.get("habits"):
                    msg = f"{msg} Pending habits: {', '.join(cond_meta['habits'][:3])}"
                db.add(Notification(
                    user_id=user_id,
                    title=rule.name,
                    message=msg,
                    category="reminder",
                    action_url="/today",
                ))
                output["notified"] = True

            rule.last_triggered_at = now_utc

        except Exception as exc:
            action_status = "failed"
            output["error"] = str(exc)

        db.add(AutomationTriggerLog(
            automation_rule_id=rule.id,
            user_id=user_id,
            trigger_event="manual" if manual else rule.trigger_type,
            status=action_status,
            output_summary=output,
            executed_at=now_utc,
        ))
        await db.commit()

        return {
            "rule_id": str(rule.id),
            "rule_name": rule.name,
            "triggered": True,
            "trigger_type": rule.trigger_type,
            "action_type": rule.action_type,
            "status": action_status,
            "output": output,
            "executed_at": now_utc.isoformat(),
        }

    @classmethod
    async def evaluate_user_automations(
        cls,
        db: AsyncSession,
        user_id: uuid.UUID,
        user: Optional[User] = None,
    ) -> List[Dict[str, Any]]:
        """Evaluate all active automation rules for a given user."""
        if user is None:
            from sqlalchemy.orm import selectinload
            user = (await db.execute(
                select(User).where(User.id == user_id).options(selectinload(User.preferences))
            )).scalar_one_or_none()

        rules = list((await db.execute(
            select(AutomationRule).where(
                AutomationRule.user_id == user_id,
                AutomationRule.is_active.is_(True),
            )
        )).scalars().all())

        results = []
        for rule in rules:
            res = await cls.execute_rule(db, rule, user=user, manual=False)
            if res.get("triggered"):
                results.append(res)
        return results
