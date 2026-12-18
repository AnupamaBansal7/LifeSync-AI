import uuid
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.calendar import CalendarEvent, DailyPlan
from app.models.focus import DomainEvent
from app.models.productivity import Goal, Habit, Task
from app.models.user import User


def _parse_hhmm(hhmm: Optional[str], default_hour: int, default_min: int = 0) -> time:
    if not hhmm or ":" not in hhmm:
        return time(default_hour, default_min)
    try:
        h, m = hhmm.strip().split(":", 1)
        return time(max(0, min(23, int(h))), max(0, min(59, int(m))))
    except ValueError:
        return time(default_hour, default_min)


def _subtract_intervals(
    base_windows: List[Tuple[datetime, datetime]],
    blocked: List[Tuple[datetime, datetime]],
) -> List[Tuple[datetime, datetime]]:
    free = list(base_windows)
    for b_start, b_end in blocked:
        next_free: List[Tuple[datetime, datetime]] = []
        for w_start, w_end in free:
            if b_end <= w_start or b_start >= w_end:
                next_free.append((w_start, w_end))
            else:
                if b_start > w_start:
                    next_free.append((w_start, b_start))
                if b_end < w_end:
                    next_free.append((b_end, w_end))
        free = next_free
    return [(s, e) for s, e in free if (e - s).total_seconds() >= 15 * 60]


def _topological_sort_tasks(tasks: List[Task]) -> Tuple[List[Task], Set[uuid.UUID]]:
    """Order tasks respecting depends_on_id prerequisites, breaking cycles safely."""
    task_map = {t.id: t for t in tasks}
    priority_rank = {"urgent": 0, "high": 1, "medium": 2, "low": 3}

    def sort_key(t: Task):
        due_ts = (t.due_date.timestamp() if t.due_date else 9999999999.0)
        return (priority_rank.get(t.priority, 2), due_ts, t.created_at.timestamp() if t.created_at else 0.0)

    ordered: List[Task] = []
    visited: Set[uuid.UUID] = set()
    in_stack: Set[uuid.UUID] = set()
    cyclic_ids: Set[uuid.UUID] = set()

    def visit(t: Task):
        if t.id in visited:
            return
        if t.id in in_stack:
            cyclic_ids.add(t.id)
            return
        in_stack.add(t.id)
        if t.depends_on_id and t.depends_on_id in task_map:
            visit(task_map[t.depends_on_id])
        in_stack.remove(t.id)
        visited.add(t.id)
        ordered.append(t)

    for candidate in sorted(tasks, key=sort_key):
        visit(candidate)
    return ordered, cyclic_ids


class PlannerService:
    """Deterministic constraint-aware daily and weekly scheduler."""

    @classmethod
    def _user_tz(cls, user: User) -> tzinfo:
        tz_name = "UTC"
        try:
            if user and user.preferences and user.preferences.timezone:
                tz_name = user.preferences.timezone
        except Exception:
            tz_name = "UTC"
        if tz_name.upper() == "UTC":
            return timezone.utc
        try:
            return ZoneInfo(tz_name)
        except Exception:
            return timezone.utc

    @classmethod
    async def generate_plan(
        cls,
        db: AsyncSession,
        user: User,
        start_date: Optional[date] = None,
        horizon_days: int = 1,
        break_minutes: int = 10,
        preferred_focus_period: str = "any",
        persist_daily_plan: bool = True,
    ) -> Dict[str, Any]:
        tz = cls._user_tz(user)
        now_local = datetime.now(tz)
        anchor_date = start_date or now_local.date()
        work_start_t = _parse_hhmm(user.profile.work_hours_start if user.profile else "09:00", 9)
        work_end_t = _parse_hhmm(user.profile.work_hours_end if user.profile else "17:00", 17)
        if datetime.combine(anchor_date, work_end_t) <= datetime.combine(anchor_date, work_start_t):
            work_end_t = time(17, 0)

        horizon = max(1, min(7, int(horizon_days)))
        horizon_start_utc = datetime.combine(anchor_date, time.min, tzinfo=tz).astimezone(timezone.utc)
        horizon_end_utc = datetime.combine(anchor_date + timedelta(days=horizon), time.min, tzinfo=tz).astimezone(timezone.utc)

        # Fetch existing calendar commitments
        ev_res = await db.execute(
            select(CalendarEvent)
            .where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.start_time < horizon_end_utc,
                CalendarEvent.end_time > horizon_start_utc,
            )
            .order_by(CalendarEvent.start_time.asc())
        )
        existing_events = list(ev_res.scalars().all())

        # Detect overlapping existing event conflicts
        conflicts: List[Dict[str, Any]] = []
        for i in range(len(existing_events)):
            a = existing_events[i]
            a_s = a.start_time if a.start_time.tzinfo else a.start_time.replace(tzinfo=timezone.utc)
            a_e = a.end_time if a.end_time.tzinfo else a.end_time.replace(tzinfo=timezone.utc)
            for j in range(i + 1, len(existing_events)):
                b = existing_events[j]
                b_s = b.start_time if b.start_time.tzinfo else b.start_time.replace(tzinfo=timezone.utc)
                b_e = b.end_time if b.end_time.tzinfo else b.end_time.replace(tzinfo=timezone.utc)
                if a_s < b_e and a_e > b_s:
                    conflicts.append({
                        "event_a_id": str(a.id),
                        "event_a_title": a.title,
                        "event_b_id": str(b.id),
                        "event_b_title": b.title,
                        "overlap_start": max(a_s, b_s).isoformat(),
                        "overlap_end": min(a_e, b_e).isoformat(),
                    })

        # Fetch pending unarchived tasks + active habits
        t_res = await db.execute(
            select(Task).where(
                Task.user_id == user.id,
                Task.is_archived.is_(False),
                Task.status.in_(["todo", "in_progress", "blocked"]),
            )
        )
        all_pending = list(t_res.scalars().all())
        ordered_tasks, cyclic_ids = _topological_sort_tasks(all_pending)

        # Build available interval map per day
        day_windows: Dict[date, List[Tuple[datetime, datetime]]] = {}
        total_workday_minutes = 0
        total_fixed_minutes = 0
        for d_off in range(horizon):
            d = anchor_date + timedelta(days=d_off)
            w_start = datetime.combine(d, work_start_t, tzinfo=tz).astimezone(timezone.utc)
            w_end = datetime.combine(d, work_end_t, tzinfo=tz).astimezone(timezone.utc)
            # Protect past hours if scheduling for today (only restrict when anchor is today and still within work hours)
            if d == now_local.date():
                now_utc = datetime.now(timezone.utc)
                if w_start < now_utc < w_end:
                    # Round up to next 5 minutes
                    rem = (5 - now_utc.minute % 5) % 5
                    w_start = (now_utc + timedelta(minutes=rem)).replace(second=0, microsecond=0)
            day_min = max(0, int((w_end - w_start).total_seconds() // 60))
            total_workday_minutes += day_min

            day_blocked: List[Tuple[datetime, datetime]] = []
            for ev in existing_events:
                ev_s = ev.start_time if ev.start_time.tzinfo else ev.start_time.replace(tzinfo=timezone.utc)
                ev_e = ev.end_time if ev.end_time.tzinfo else ev.end_time.replace(tzinfo=timezone.utc)
                c_s, c_e = max(ev_s, w_start), min(ev_e, w_end)
                if c_e > c_s:
                    day_blocked.append((c_s, c_e))
                    total_fixed_minutes += int((c_e - c_s).total_seconds() // 60)

            day_windows[d] = _subtract_intervals([(w_start, w_end)] if day_min >= 15 else [], day_blocked)

        # Schedule tasks deterministically respecting dependencies, deadlines, and break buffers
        scheduled_blocks: List[Dict[str, Any]] = []
        scheduled_end_by_task: Dict[uuid.UUID, datetime] = {}
        unscheduled_tasks: List[Dict[str, Any]] = []
        infeasible_deadlines: List[Dict[str, Any]] = []

        for task in ordered_tasks:
            if task.status == "blocked" or task.id in cyclic_ids:
                unscheduled_tasks.append({
                    "task_id": str(task.id),
                    "title": task.title,
                    "estimated_minutes": task.estimated_minutes,
                    "reason": "Blocked status or unresolved dependency cycle.",
                })
                continue

            if task.depends_on_id and task.depends_on_id not in scheduled_end_by_task:
                # Check if prerequisite is unscheduled pending task
                if any(t.id == task.depends_on_id for t in all_pending):
                    unscheduled_tasks.append({
                        "task_id": str(task.id),
                        "title": task.title,
                        "estimated_minutes": task.estimated_minutes,
                        "reason": "Prerequisite task could not be scheduled earlier.",
                    })
                    continue

            dur = max(15, min(240, int(task.estimated_minutes or 30)))
            earliest_start = scheduled_end_by_task.get(task.depends_on_id) if task.depends_on_id else None
            due_utc = None
            if task.due_date:
                due_utc = task.due_date if task.due_date.tzinfo else task.due_date.replace(tzinfo=timezone.utc)

            placed = False
            candidate_days = [anchor_date + timedelta(days=i) for i in range(horizon)]
            for d in candidate_days:
                windows = day_windows.get(d, [])
                # Optionally prefer morning or afternoon windows first
                if preferred_focus_period == "morning":
                    noon = datetime.combine(d, time(12, 0), tzinfo=tz).astimezone(timezone.utc)
                    windows_sorted = sorted(windows, key=lambda w: (0 if w[0] < noon else 1, w[0]))
                elif preferred_focus_period == "afternoon":
                    noon = datetime.combine(d, time(12, 0), tzinfo=tz).astimezone(timezone.utc)
                    windows_sorted = sorted(windows, key=lambda w: (0 if w[0] >= noon else 1, w[0]))
                else:
                    windows_sorted = sorted(windows, key=lambda w: w[0])

                for w_idx, (w_s, w_e) in enumerate(windows_sorted):
                    eff_s = max(w_s, earliest_start) if earliest_start else w_s
                    slot_end = eff_s + timedelta(minutes=dur)
                    if slot_end <= w_e:
                        if due_utc and slot_end > due_utc:
                            # Cannot finish before due_date in this slot; keep checking only if earlier? No, chronological
                            continue
                        scheduled_blocks.append({
                            "task_id": str(task.id),
                            "title": task.title,
                            "priority": task.priority,
                            "role": task.role_context,
                            "date": d.isoformat(),
                            "start_time": eff_s.isoformat(),
                            "end_time": slot_end.isoformat(),
                            "time": f"{eff_s.astimezone(tz).strftime('%H:%M')} - {slot_end.astimezone(tz).strftime('%H:%M')}",
                            "estimated_minutes": dur,
                            "explanation": f"Placed in available {dur}m window ({task.priority} priority).",
                        })
                        scheduled_end_by_task[task.id] = slot_end

                        # Consume interval + break buffer from day_windows[d]
                        consumed_end = min(w_e, slot_end + timedelta(minutes=break_minutes))
                        day_windows[d] = _subtract_intervals(day_windows[d], [(eff_s, consumed_end)])
                        placed = True
                        break
                if placed:
                    break

            if not placed:
                reason = "Insufficient contiguous free workday capacity inside horizon."
                if due_utc and due_utc <= horizon_end_utc:
                    reason = f"Deadline {due_utc.date().isoformat()} cannot be met given existing fixed commitments."
                    infeasible_deadlines.append({
                        "task_id": str(task.id),
                        "title": task.title,
                        "due_date": due_utc.isoformat(),
                        "estimated_minutes": dur,
                        "reason": reason,
                    })
                unscheduled_tasks.append({
                    "task_id": str(task.id),
                    "title": task.title,
                    "estimated_minutes": dur,
                    "reason": reason,
                })

        scheduled_task_minutes = sum(b["estimated_minutes"] for b in scheduled_blocks)
        capacity_summary = {
            "horizon_days": horizon,
            "available_workday_minutes": total_workday_minutes,
            "fixed_commitments_minutes": total_fixed_minutes,
            "scheduled_task_minutes": scheduled_task_minutes,
            "remaining_free_minutes": max(0, total_workday_minutes - total_fixed_minutes - scheduled_task_minutes),
        }

        summary_text = (
            f"Scheduled {len(scheduled_blocks)} task block(s) ({scheduled_task_minutes}m) across {horizon} day(s), "
            f"preserving {len(existing_events)} fixed commitment(s). "
            + (
                f"{len(infeasible_deadlines)} task deadline(s) infeasible under current constraints."
                if infeasible_deadlines
                else (f"{len(unscheduled_tasks)} lower-priority item(s) deferred." if unscheduled_tasks else "All active items fit within working hours.")
            )
        )

        plan_id: Optional[str] = None
        if persist_daily_plan:
            existing_plan = (
                await db.execute(
                    select(DailyPlan).where(DailyPlan.user_id == user.id, DailyPlan.plan_date == anchor_date)
                )
            ).scalar_one_or_none()
            insights_payload = {
                "capacity_summary": capacity_summary,
                "unscheduled_tasks": unscheduled_tasks,
                "infeasible_deadlines": infeasible_deadlines,
                "conflicts": conflicts,
                "break_minutes": break_minutes,
                "preferred_focus_period": preferred_focus_period,
            }
            if existing_plan:
                existing_plan.summary = summary_text
                existing_plan.schedule_blocks = scheduled_blocks
                existing_plan.ai_insights = insights_payload
                existing_plan.status = "draft"
                plan_obj = existing_plan
            else:
                plan_obj = DailyPlan(
                    user_id=user.id,
                    plan_date=anchor_date,
                    summary=summary_text,
                    schedule_blocks=scheduled_blocks,
                    ai_insights=insights_payload,
                    status="draft",
                )
                db.add(plan_obj)
            await db.commit()
            await db.refresh(plan_obj)
            plan_id = str(plan_obj.id)

        return {
            "plan_id": plan_id,
            "plan_date": anchor_date.isoformat(),
            "summary": summary_text,
            "status": "draft",
            "scheduled_blocks": scheduled_blocks,
            "unscheduled_tasks": unscheduled_tasks,
            "infeasible_deadlines": infeasible_deadlines,
            "conflicts": conflicts,
            "capacity_summary": capacity_summary,
            "fixed_events": [
                {
                    "id": str(ev.id),
                    "title": ev.title,
                    "start_time": ev.start_time.isoformat(),
                    "end_time": ev.end_time.isoformat(),
                    "is_locked": ev.is_locked,
                    "event_type": ev.event_type,
                }
                for ev in existing_events
            ],
        }

    @classmethod
    async def apply_plan(cls, db: AsyncSession, user: User, plan_id: uuid.UUID) -> Dict[str, Any]:
        plan = (
            await db.execute(select(DailyPlan).where(DailyPlan.id == plan_id, DailyPlan.user_id == user.id))
        ).scalar_one_or_none()
        if not plan:
            raise ValueError("Daily plan not found")

        created_events = 0
        for blk in plan.schedule_blocks or []:
            s_iso = blk.get("start_time")
            e_iso = blk.get("end_time")
            t_id_raw = blk.get("task_id")
            if not s_iso or not e_iso:
                continue
            s_dt = datetime.fromisoformat(s_iso)
            e_dt = datetime.fromisoformat(e_iso)
            t_uuid = uuid.UUID(t_id_raw) if t_id_raw else None

            # Idempotency check: do not duplicate if block for this task & start_time already exists
            dup_stmt = select(CalendarEvent).where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.start_time == s_dt,
                CalendarEvent.title == f"Focus: {blk.get('title', 'Task')}"[:255],
            )
            if (await db.execute(dup_stmt)).scalar_one_or_none():
                continue

            db.add(
                CalendarEvent(
                    user_id=user.id,
                    task_id=t_uuid,
                    title=f"Focus: {blk.get('title', 'Task')}"[:255],
                    role_context=blk.get("role", "personal"),
                    event_type="time_block",
                    start_time=s_dt,
                    end_time=e_dt,
                    is_locked=False,
                    source="ai_suggested",
                )
            )
            created_events += 1

        plan.status = "active"
        db.add(
            DomainEvent(
                user_id=user.id,
                event_type="daily_plan.applied",
                entity_type="daily_plan",
                entity_id=plan.id,
                payload={"created_events": created_events},
            )
        )
        await db.commit()
        await db.refresh(plan)
        return {
            "plan_id": str(plan.id),
            "status": plan.status,
            "created_events": created_events,
        }

    @classmethod
    async def adaptive_replan(cls, db: AsyncSession, user: User, target_date: Optional[date] = None) -> Dict[str, Any]:
        """Re-compute feasible blocks around newly added/locked commitments and explain proposed shifts."""
        tz = cls._user_tz(user)
        anchor = target_date or datetime.now(tz).date()

        # Find existing unlocked ai_suggested / task_block events that might conflict with locked events
        day_start = datetime.combine(anchor, time.min, tzinfo=tz).astimezone(timezone.utc)
        day_end = day_start + timedelta(days=1)
        evs = list(
            (
                await db.execute(
                    select(CalendarEvent).where(
                        CalendarEvent.user_id == user.id,
                        CalendarEvent.start_time < day_end,
                        CalendarEvent.end_time > day_start,
                    )
                )
            )
            .scalars()
            .all()
        )
        locked = [e for e in evs if e.is_locked or e.source in ("local", "google_calendar")]
        flexible = [e for e in evs if not e.is_locked and e.source in ("ai_suggested", "task_block")]

        proposed_moves: List[Dict[str, Any]] = []
        # Temporarily note colliding flexible blocks
        for f_ev in flexible:
            f_s = f_ev.start_time if f_ev.start_time.tzinfo else f_ev.start_time.replace(tzinfo=timezone.utc)
            f_e = f_ev.end_time if f_ev.end_time.tzinfo else f_ev.end_time.replace(tzinfo=timezone.utc)
            for l_ev in locked:
                l_s = l_ev.start_time if l_ev.start_time.tzinfo else l_ev.start_time.replace(tzinfo=timezone.utc)
                l_e = l_ev.end_time if l_ev.end_time.tzinfo else l_ev.end_time.replace(tzinfo=timezone.utc)
                if f_s < l_e and f_e > l_s:
                    proposed_moves.append({
                        "event_id": str(f_ev.id),
                        "title": f_ev.title,
                        "previous_start": f_s.isoformat(),
                        "collided_with": l_ev.title,
                        "reason": f"Overlaps fixed commitment '{l_ev.title}'",
                    })

        fresh_plan = await cls.generate_plan(db, user, start_date=anchor, horizon_days=2, persist_daily_plan=True)
        return {
            "replan_date": anchor.isoformat(),
            "detected_collisions": proposed_moves,
            "fresh_plan": fresh_plan,
        }
