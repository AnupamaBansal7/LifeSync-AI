from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.ai_system import ActionApproval, AgentRun
from app.models.automation import Notification
from app.models.calendar import CalendarEvent, DailyPlan
from app.models.productivity import Goal, Habit, HabitLog, Project, Task
from app.models.shadow_execution import TransactionPlan
from app.models.user import User
from app.models.workflow import WorkflowExecution

router = APIRouter(prefix="/dashboard", tags=["Personalized Dashboard"])


def _parse_hhmm_minutes(hhmm: Optional[str], fallback_minutes: int) -> int:
    if not hhmm or ":" not in hhmm:
        return fallback_minutes
    try:
        h, m = hhmm.strip().split(":", 1)
        hour = max(0, min(23, int(h)))
        minute = max(0, min(59, int(m)))
        return hour * 60 + minute
    except ValueError:
        return fallback_minutes


def _score_task_priority(
    task: Task,
    goal_map: Dict[Any, Goal],
    incomplete_task_ids: Set[Any],
    now_utc: datetime,
    today_local: date,
    remaining_capacity_minutes: int,
) -> Tuple[int, List[str], Optional[str], bool]:
    """Deterministic, explainable Today task priority ranker."""
    reasons: List[str] = []
    score = 0

    priority_weights = {"urgent": 40, "high": 28, "medium": 15, "low": 5}
    p_weight = priority_weights.get(task.priority or "medium", 10)
    score += p_weight
    if task.priority in ("urgent", "high"):
        reasons.append(f"Priority: {task.priority.capitalize()}")

    is_blocked = bool(
        task.status == "blocked"
        or (task.depends_on_id and task.depends_on_id in incomplete_task_ids)
    )
    if is_blocked:
        score -= 50
        reasons.append("Blocked by incomplete dependency")

    if task.status == "in_progress":
        score += 10
        reasons.append("Already in progress")

    if task.due_date:
        due_utc = task.due_date if task.due_date.tzinfo else task.due_date.replace(tzinfo=timezone.utc)
        due_local_date = due_utc.date()
        delta_days = (due_local_date - today_local).days
        if due_utc < now_utc or delta_days < 0:
            days_late = max(1, abs(delta_days))
            score += 35
            reasons.append(f"Overdue by {days_late} day{'s' if days_late > 1 else ''}")
        elif delta_days == 0:
            score += 25
            reasons.append("Due today")
        elif delta_days <= 2:
            score += 15
            reasons.append("Due within 48 hours")
        elif delta_days <= 7:
            score += 8
            reasons.append(f"Due in {delta_days} days")

    goal_title: Optional[str] = None
    if task.goal_id and task.goal_id in goal_map:
        g = goal_map[task.goal_id]
        goal_title = g.title
        score += 12
        reasons.append(f"Supports goal: {g.title}")

    est = max(5, int(task.estimated_minutes or 30))
    if est <= min(45, max(15, remaining_capacity_minutes)):
        score += 6
        reasons.append(f"Fits focus window ({est}m)")

    if task.created_at:
        created_utc = task.created_at if task.created_at.tzinfo else task.created_at.replace(tzinfo=timezone.utc)
        age_days = (now_utc - created_utc).days
        if age_days >= 7:
            score += 6
            reasons.append(f"Aging backlog ({age_days}d)")

    if not reasons:
        reasons.append("Active task in selected workspace")

    return score, reasons, goal_title, is_blocked


@router.get("/summary")
async def get_role_aware_dashboard(
    role_context: Optional[str] = Query(default="personal"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Timezone-aware local clock for today & greeting
    try:
        from zoneinfo import ZoneInfo

        user_tz_str = (
            current_user.preferences.timezone
            if current_user.preferences and current_user.preferences.timezone
            else "UTC"
        )
        user_tz = ZoneInfo(user_tz_str)
        user_now = datetime.now(user_tz)
    except Exception:
        user_tz = timezone.utc
        user_now = datetime.now(timezone.utc)
        user_tz_str = "UTC"

    now = datetime.now(timezone.utc)
    today = user_now.date()
    today_start_utc = datetime.combine(today, time.min, tzinfo=user_tz).astimezone(timezone.utc)
    today_end_utc = today_start_utc + timedelta(days=1)
    active_role = role_context or "personal"

    # Tasks query (fetch all incomplete user tasks for dependency resolution + role tasks)
    all_user_tasks_res = await db.execute(
        select(Task).where(Task.user_id == current_user.id)
    )
    all_user_tasks = list(all_user_tasks_res.scalars().all())
    incomplete_task_ids = {t.id for t in all_user_tasks if t.status in ("todo", "in_progress", "blocked")}

    if active_role != "all":
        all_tasks = [t for t in all_user_tasks if t.role_context in (active_role, "personal")]
    else:
        all_tasks = all_user_tasks

    completed_tasks = [t for t in all_tasks if t.status == "completed"]
    blocked_tasks = [
        t
        for t in all_tasks
        if t.status == "blocked"
        or (t.status in ("todo", "in_progress") and t.depends_on_id and t.depends_on_id in incomplete_task_ids)
    ]
    pending_tasks = [t for t in all_tasks if t.status in ("todo", "in_progress", "blocked")]
    overdue_tasks = [
        t
        for t in pending_tasks
        if t.due_date and (t.due_date if t.due_date.tzinfo else t.due_date.replace(tzinfo=timezone.utc)) < now
    ]

    # Goals & Projects
    g_stmt = select(Goal).where(Goal.user_id == current_user.id).options(selectinload(Goal.milestones))
    if active_role != "all":
        g_stmt = g_stmt.where(Goal.role_context.in_([active_role, "personal"]))
    g_res = await db.execute(g_stmt.order_by(Goal.progress_percent.asc()))
    goals = list(g_res.scalars().all())
    goal_map = {g.id: g for g in goals}

    p_stmt = select(Project).where(Project.user_id == current_user.id, Project.status == "active")
    if active_role != "all":
        p_stmt = p_stmt.where(Project.role_context.in_([active_role, "personal"]))
    projects = list((await db.execute(p_stmt)).scalars().all())
    project_map = {p.id: p for p in projects}

    # Calendar Events overlapping today + upcoming
    ev_today_stmt = select(CalendarEvent).where(
        CalendarEvent.user_id == current_user.id,
        CalendarEvent.start_time < today_end_utc,
        CalendarEvent.end_time > today_start_utc,
    )
    if active_role != "all":
        ev_today_stmt = ev_today_stmt.where(CalendarEvent.role_context.in_([active_role, "personal"]))
    today_events = list((await db.execute(ev_today_stmt.order_by(CalendarEvent.start_time.asc()))).scalars().all())

    ev_upcoming_stmt = select(CalendarEvent).where(
        CalendarEvent.user_id == current_user.id,
        CalendarEvent.end_time >= now - timedelta(hours=1),
    )
    if active_role != "all":
        ev_upcoming_stmt = ev_upcoming_stmt.where(CalendarEvent.role_context.in_([active_role, "personal"]))
    upcoming_events = list(
        (await db.execute(ev_upcoming_stmt.order_by(CalendarEvent.start_time.asc()).limit(10))).scalars().all()
    )

    # Workload Capacity (user work hours minus today's scheduled events and today/overdue tasks)
    work_start_str = (
        current_user.profile.work_hours_start
        if current_user.profile and current_user.profile.work_hours_start
        else "09:00"
    )
    work_end_str = (
        current_user.profile.work_hours_end
        if current_user.profile and current_user.profile.work_hours_end
        else "17:00"
    )
    start_min = _parse_hhmm_minutes(work_start_str, 9 * 60)
    end_min = _parse_hhmm_minutes(work_end_str, 17 * 60)
    if end_min <= start_min:
        end_min = min(24 * 60, start_min + 480)
    workday_minutes = max(60, end_min - start_min)

    scheduled_event_minutes = 0
    for ev in today_events:
        ev_start = ev.start_time if ev.start_time.tzinfo else ev.start_time.replace(tzinfo=timezone.utc)
        ev_end = ev.end_time if ev.end_time.tzinfo else ev.end_time.replace(tzinfo=timezone.utc)
        clamped_start = max(ev_start, today_start_utc)
        clamped_end = min(ev_end, today_end_utc)
        if clamped_end > clamped_start:
            scheduled_event_minutes += int((clamped_end - clamped_start).total_seconds() // 60)

    today_relevant_tasks = [
        t
        for t in pending_tasks
        if not t.due_date
        or (t.due_date if t.due_date.tzinfo else t.due_date.replace(tzinfo=timezone.utc)) <= today_end_utc
        or t.priority in ("urgent", "high")
    ]
    estimated_today_task_minutes = sum(max(5, int(t.estimated_minutes or 30)) for t in today_relevant_tasks[:8])
    total_committed = scheduled_event_minutes + estimated_today_task_minutes
    remaining_capacity_minutes = max(0, workday_minutes - total_committed)
    utilization_percent = round(min(200.0, (total_committed / workday_minutes) * 100.0), 1)
    is_overcommitted = total_committed > workday_minutes

    workload_capacity = {
        "workday_minutes": workday_minutes,
        "work_hours_start": work_start_str,
        "work_hours_end": work_end_str,
        "scheduled_event_minutes": scheduled_event_minutes,
        "estimated_task_minutes": estimated_today_task_minutes,
        "remaining_capacity_minutes": remaining_capacity_minutes,
        "utilization_percent": utilization_percent,
        "is_overcommitted": is_overcommitted,
        "overcommitment_minutes": max(0, total_committed - workday_minutes),
    }

    # Explainable Ranked Today's Priorities
    scored_tasks: List[Tuple[int, Task, List[str], Optional[str], bool]] = []
    for t in pending_tasks:
        score, reasons, goal_title, is_blocked = _score_task_priority(
            t, goal_map, incomplete_task_ids, now, today, remaining_capacity_minutes
        )
        scored_tasks.append((score, t, reasons, goal_title, is_blocked))
    scored_tasks.sort(key=lambda x: x[0], reverse=True)
    ranked_priorities = scored_tasks[:5]

    # Interactive Daily Timeline + Conflict Detection
    timeline_items: List[Dict[str, Any]] = []
    for idx, ev in enumerate(today_events):
        ev_start = ev.start_time if ev.start_time.tzinfo else ev.start_time.replace(tzinfo=timezone.utc)
        ev_end = ev.end_time if ev.end_time.tzinfo else ev.end_time.replace(tzinfo=timezone.utc)
        has_conflict = False
        for jdx, other in enumerate(today_events):
            if idx == jdx:
                continue
            o_start = other.start_time if other.start_time.tzinfo else other.start_time.replace(tzinfo=timezone.utc)
            o_end = other.end_time if other.end_time.tzinfo else other.end_time.replace(tzinfo=timezone.utc)
            if ev_start < o_end and ev_end > o_start:
                has_conflict = True
                break
        timeline_items.append({
            "id": str(ev.id),
            "item_type": "event",
            "title": ev.title,
            "event_type": ev.event_type,
            "start_time": ev.start_time.isoformat(),
            "end_time": ev.end_time.isoformat(),
            "is_locked": ev.is_locked,
            "editable": not ev.is_locked,
            "has_conflict": has_conflict,
            "role_context": ev.role_context,
        })

    # Habits & Today's completion
    h_stmt = select(Habit).where(Habit.user_id == current_user.id, Habit.is_active.is_(True))
    if active_role != "all":
        h_stmt = h_stmt.where(Habit.role_context.in_([active_role, "personal"]))
    h_res = await db.execute(h_stmt.order_by(Habit.current_streak.desc()).limit(8))
    habits = list(h_res.scalars().all())

    habit_ids = [h.id for h in habits]
    completed_habit_ids: Set[Any] = set()
    if habit_ids:
        today_logs_res = await db.execute(
            select(HabitLog.habit_id).where(
                HabitLog.habit_id.in_(habit_ids),
                HabitLog.log_date == today,
                HabitLog.completed.is_(True),
            )
        )
        completed_habit_ids = set(today_logs_res.scalars().all())

    habits_with_status = [
        {
            "id": str(h.id),
            "title": h.title,
            "frequency": h.frequency,
            "target_days_per_week": h.target_days_per_week,
            "current_streak": h.current_streak,
            "longest_streak": h.longest_streak,
            "completed_today": h.id in completed_habit_ids,
            "role_context": h.role_context,
        }
        for h in habits
    ]

    # Goal & Project Attention Items
    attention_items: List[Dict[str, Any]] = []
    for g in goals:
        delayed_ms = [m for m in g.milestones if not m.is_completed and m.target_date and m.target_date < today]
        if delayed_ms:
            attention_items.append({
                "kind": "goal_milestone",
                "entity_id": str(g.id),
                "title": g.title,
                "reason": f"{len(delayed_ms)} delayed milestone{'s' if len(delayed_ms) > 1 else ''} (earliest: {delayed_ms[0].title})",
                "urgency": "high",
                "progress_percent": g.progress_percent,
                "route": f"/goals/{g.id}",
            })
        elif g.target_date and (g.target_date - today).days <= 14 and g.progress_percent < 80:
            days_left = (g.target_date - today).days
            attention_items.append({
                "kind": "goal_deadline",
                "entity_id": str(g.id),
                "title": g.title,
                "reason": f"Target date in {days_left}d with {g.progress_percent:.0f}% progress"
                if days_left >= 0
                else f"Past target date by {abs(days_left)}d ({g.progress_percent:.0f}% complete)",
                "urgency": "urgent" if days_left < 0 else "medium",
                "progress_percent": g.progress_percent,
                "route": f"/goals/{g.id}",
            })

    for t in blocked_tasks[:3]:
        proj = project_map.get(t.project_id) if t.project_id else None
        attention_items.append({
            "kind": "blocked_task",
            "entity_id": str(t.id),
            "title": t.title,
            "reason": f"Blocked task{f' in {proj.name}' if proj else ''}",
            "urgency": "medium",
            "route": f"/tasks/{t.id}",
        })

    # Latest Daily Plan
    plan_res = await db.execute(
        select(DailyPlan).where(DailyPlan.user_id == current_user.id).order_by(DailyPlan.plan_date.desc()).limit(1)
    )
    latest_plan = plan_res.scalar_one_or_none()

    # Notifications & AI Action Center (ActionApproval + TransactionPlan + Failed Workflows)
    notifs_res = await db.execute(
        select(Notification)
        .where(Notification.user_id == current_user.id, Notification.is_read.is_(False))
        .order_by(Notification.created_at.desc())
        .limit(5)
    )
    unread_notifications = list(notifs_res.scalars().all())

    approvals_res = await db.execute(
        select(ActionApproval)
        .where(ActionApproval.user_id == current_user.id, ActionApproval.status == "pending")
        .order_by(ActionApproval.created_at.desc())
        .limit(6)
    )
    pending_approvals = list(approvals_res.scalars().all())

    tx_plans_res = await db.execute(
        select(TransactionPlan)
        .where(
            TransactionPlan.user_id == current_user.id,
            TransactionPlan.status.in_(["AWAITING_APPROVAL", "SIMULATED"]),
        )
        .options(selectinload(TransactionPlan.steps))
        .order_by(TransactionPlan.created_at.desc())
        .limit(5)
    )
    pending_tx_plans = list(tx_plans_res.scalars().all())

    failed_wf_res = await db.execute(
        select(WorkflowExecution)
        .where(WorkflowExecution.user_id == current_user.id, WorkflowExecution.status == "failed")
        .order_by(WorkflowExecution.created_at.desc())
        .limit(3)
    )
    failed_workflows = list(failed_wf_res.scalars().all())

    # Explainable Productivity Score
    has_tracked_items = bool(all_tasks or habits)
    task_points = round((len(completed_tasks) / len(all_tasks)) * 60.0, 1) if all_tasks else 0.0
    habit_points = round((len(completed_habit_ids) / len(habits)) * 40.0, 1) if habits else 0.0
    if all_tasks and not habits:
        habit_points = 0.0
        task_points = round((len(completed_tasks) / len(all_tasks)) * 100.0, 1)
    elif habits and not all_tasks:
        task_points = 0.0
        habit_points = round((len(completed_habit_ids) / len(habits)) * 100.0, 1)
    overdue_penalty = round(min(len(overdue_tasks) * 5.0, 25.0), 1)
    final_score = int(max(0, min(100, round(task_points + habit_points - overdue_penalty)))) if has_tracked_items else 0
    productivity_breakdown = {
        "has_data": has_tracked_items,
        "task_completion_points": task_points,
        "habit_consistency_points": habit_points,
        "overdue_penalty_points": overdue_penalty,
        "formula_note": (
            "Weighted combination of task completion rate and today's habit completion rate minus overdue penalties."
            if has_tracked_items
            else "Create tasks or habits to calculate your real-time execution score."
        ),
    }

    role_highlights: Dict[str, Any] = {
        "title": f"{active_role.capitalize()} Workspace" if active_role != "all" else "All Life Areas",
        "habits_to_check": max(0, len(habits) - len(completed_habit_ids)),
        "active_goals": len(goals),
        "focus_recommendation": (
            f"Overcommitted by {workload_capacity['overcommitment_minutes']}m — defer or delegate lower-priority backlog items."
            if is_overcommitted
            else f"{remaining_capacity_minutes}m of unscheduled focus capacity remaining in your {work_start_str}–{work_end_str} workday."
        ),
    }

    hour = user_now.hour
    if 5 <= hour < 12:
        greeting = "Good morning"
    elif 12 <= hour < 17:
        greeting = "Good afternoon"
    elif 17 <= hour < 22:
        greeting = "Good evening"
    else:
        greeting = "Good night"

    user_display_name = (
        current_user.full_name
        if current_user.full_name and current_user.full_name.strip()
        else current_user.email.split("@")[0].capitalize()
    )

    try:
        from app.services.integrations_service import IntegrationsService

        email_intelligence = await IntegrationsService.get_email_intelligence_summary(db, current_user.id)
    except Exception:
        email_intelligence = {
            "connected": False,
            "unread_count": 0,
            "important_count": 0,
            "unread_important_messages": [],
            "emails_needing_reply": [],
            "extracted_deadlines": [],
            "connected_provider": "none",
            "account_email": None,
        }

    # Real Agent Runs only (no synthetic hardcoded fallback items)
    runs_res = await db.execute(
        select(AgentRun)
        .where(AgentRun.user_id == current_user.id)
        .order_by(AgentRun.created_at.desc())
        .limit(6)
    )
    recent_runs = list(runs_res.scalars().all())
    agent_activity = [
        {
            "id": str(r.id),
            "agent_name": f"{r.detected_intent.replace('_', ' ').title().replace(' ', '')}Agent",
            "status": "Waiting for Approval" if r.status == "awaiting_approval" else r.status.capitalize(),
            "assignment": (r.user_query[:65] + "...") if len(r.user_query or "") > 65 else (r.user_query or "Agent operation"),
            "started_at": r.created_at.isoformat() if r.created_at else now.isoformat(),
            "completed_at": r.updated_at.isoformat() if (r.status in ("completed", "failed") and r.updated_at) else None,
            "result_summary": r.final_response or r.error_message or "Completed",
        }
        for r in recent_runs
    ]

    # Grounded Daily Briefing synthesized exclusively from real DB records
    briefing_highlights = [
        f"{len(today_events)} calendar event{'s' if len(today_events) != 1 else ''} on today's schedule ({scheduled_event_minutes}m committed).",
        f"{len(pending_tasks)} open task{'s' if len(pending_tasks) != 1 else ''}{f' ({len(overdue_tasks)} overdue)' if overdue_tasks else ''}.",
        f"{len(completed_habit_ids)}/{len(habits)} habits completed today.",
    ]
    briefing_recommendations: List[str] = []
    if overdue_tasks:
        briefing_recommendations.append(f"Clear overdue task '{overdue_tasks[0].title}' first or reschedule it intentionally.")
    elif ranked_priorities:
        briefing_recommendations.append(f"Top focus recommendation: '{ranked_priorities[0][1].title}' ({ranked_priorities[0][2][0]}).")
    if is_overcommitted:
        briefing_recommendations.append(f"Today's load exceeds workday hours by {workload_capacity['overcommitment_minutes']}m — run Planner to rebalance.")
    if pending_tx_plans or pending_approvals:
        total_pending_ai = len(pending_tx_plans) + len(pending_approvals)
        briefing_recommendations.append(f"Review {total_pending_ai} pending AI action proposal{'s' if total_pending_ai != 1 else ''} in the Action Center.")

    daily_briefing = {
        "date_iso": today.isoformat(),
        "local_date_label": user_now.strftime("%A, %B %d, %Y"),
        "summary": (
            latest_plan.summary
            if latest_plan and latest_plan.plan_date == today
            else f"{greeting}, {user_display_name}. You have {len(today_events)} scheduled event(s), {len(pending_tasks)} open task(s), and {remaining_capacity_minutes}m of available focus time today."
        ),
        "highlights": briefing_highlights,
        "recommendations": briefing_recommendations or ["Your schedule has open capacity. Capture your next priority or start a focus session."],
        "source": "persisted_plan" if (latest_plan and latest_plan.plan_date == today) else "live_synthesis",
    }

    # Proactive Insights
    proactive_insights = []
    if overdue_tasks:
        proactive_insights.append({
            "type": "deadline",
            "urgency": "urgent",
            "title": f"{len(overdue_tasks)} task{'s are' if len(overdue_tasks) > 1 else ' is'} past deadline",
            "description": f"Prioritize '{overdue_tasks[0].title}' to keep your delivery schedule on track.",
            "action_text": "Open Tasks",
            "tab": "tasks",
        })
    if is_overcommitted:
        proactive_insights.append({
            "type": "workload",
            "urgency": "high",
            "title": f"Overcommitted by {workload_capacity['overcommitment_minutes']}m today",
            "description": "Scheduled meetings and queued tasks exceed your configured working hours.",
            "action_text": "Open Planner",
            "tab": "calendar",
        })
    if email_intelligence.get("connected") and email_intelligence.get("unread_count", 0) > 0:
        first_subj = (email_intelligence.get("unread_important_messages") or [{}])[0].get("subject", "Recent unread messages")
        proactive_insights.append({
            "type": "email",
            "urgency": "medium",
            "title": f"{email_intelligence.get('unread_count')} unread email{'s' if email_intelligence.get('unread_count') > 1 else ''} in inbox",
            "description": f"Top item: {first_subj}",
            "action_text": "Open Email Hub",
            "tab": "email",
        })
    if habits and len(completed_habit_ids) < len(habits):
        missed_count = len(habits) - len(completed_habit_ids)
        proactive_insights.append({
            "type": "habit",
            "urgency": "medium",
            "title": f"{missed_count} habit{'s' if missed_count > 1 else ''} left for today",
            "description": "Check off today's remaining habits to extend your streak.",
            "action_text": "View Habits",
            "tab": "habits",
        })

    return {
        "greeting": f"{greeting}, {user_display_name}",
        "user_name": user_display_name,
        "local_date_label": user_now.strftime("%A, %B %d, %Y"),
        "current_time_iso": user_now.isoformat(),
        "user_timezone": user_tz_str,
        "active_role": active_role,
        "productivity_score": final_score,
        "productivity_breakdown": productivity_breakdown,
        "workload_capacity": workload_capacity,
        "daily_briefing": daily_briefing,
        "metrics": {
            "total_tasks": len(all_tasks),
            "completed_tasks": len(completed_tasks),
            "pending_tasks": len(pending_tasks),
            "overdue_tasks": len(overdue_tasks),
            "active_goals": len(goals),
            "active_habits": len(habits),
            "completed_habits_today": len(completed_habit_ids),
            "upcoming_events_count": len(upcoming_events),
            "pending_approvals_count": len(pending_approvals) + len(pending_tx_plans),
            "unread_notifications_count": len(unread_notifications),
            "unread_emails_count": email_intelligence.get("unread_count", 0),
        },
        "today_priorities": [
            {
                "id": str(t.id),
                "title": t.title,
                "priority": t.priority,
                "status": t.status,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "estimated_minutes": t.estimated_minutes,
                "role_context": t.role_context,
                "goal_id": str(t.goal_id) if t.goal_id else None,
                "goal_title": goal_title,
                "is_blocked": is_blocked,
                "priority_score": score,
                "priority_reasons": reasons,
            }
            for score, t, reasons, goal_title, is_blocked in ranked_priorities
        ],
        "timeline_items": timeline_items,
        "upcoming_events": [
            {
                "id": str(e.id),
                "title": e.title,
                "event_type": e.event_type,
                "start_time": e.start_time.isoformat(),
                "end_time": e.end_time.isoformat(),
                "is_locked": e.is_locked,
                "role_context": e.role_context,
            }
            for e in upcoming_events
        ],
        "habits": habits_with_status,
        "goals": [
            {
                "id": str(g.id),
                "title": g.title,
                "progress_percent": g.progress_percent,
                "horizon": g.horizon,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "milestones_count": len(g.milestones),
                "completed_milestones": sum(1 for m in g.milestones if m.is_completed),
            }
            for g in goals
        ],
        "attention_items": attention_items,
        "action_center": {
            "pending_transaction_plans": [
                {
                    "id": str(p.id),
                    "intent_summary": p.intent_summary,
                    "status": p.status,
                    "steps_count": len(p.steps),
                    "created_at": p.created_at.isoformat() if p.created_at else now.isoformat(),
                }
                for p in pending_tx_plans
            ],
            "pending_approvals": [
                {
                    "id": str(a.id),
                    "agent_name": a.agent_name,
                    "tool_name": a.tool_name,
                    "action_summary": a.action_summary,
                    "created_at": a.created_at.isoformat() if a.created_at else now.isoformat(),
                }
                for a in pending_approvals
            ],
            "failed_workflows": [
                {
                    "id": str(w.id),
                    "name": w.name,
                    "error_message": w.error_message or "Workflow execution failed",
                    "created_at": w.created_at.isoformat() if w.created_at else now.isoformat(),
                }
                for w in failed_workflows
            ],
        },
        "daily_plan": {
            "summary": latest_plan.summary if latest_plan else daily_briefing["summary"],
            "blocks": latest_plan.schedule_blocks if latest_plan else [],
        },
        "role_highlights": role_highlights,
        "email_intelligence": email_intelligence,
        "agent_activity": agent_activity,
        "proactive_insights": proactive_insights,
        "recent_notifications": [
            {
                "id": str(n.id),
                "title": n.title,
                "message": n.message,
                "category": n.category,
                "created_at": n.created_at.isoformat() if n.created_at else now.isoformat(),
            }
            for n in unread_notifications
        ],
    }
