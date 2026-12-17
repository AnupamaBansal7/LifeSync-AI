import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.ai_system import AgentRun
from app.models.automation import AutomationTriggerLog
from app.models.focus import FocusSession
from app.models.productivity import Goal, Habit, HabitLog, Project, Task
from app.models.reviews import WeeklyReview
from app.models.shadow_execution import TransactionPlan
from app.models.user import User
from app.services.planner_service import PlannerService


class WeeklyReviewService:
    """Computes genuine weekly metrics, evidence-backed behavioral patterns, and next-week plan proposals."""

    @classmethod
    async def generate_review(
        cls,
        db: AsyncSession,
        user: User,
        week_end: Optional[date] = None,
    ) -> WeeklyReview:
        end_d = week_end or datetime.now(timezone.utc).date()
        start_d = end_d - timedelta(days=6)
        start_dt = datetime.combine(start_d, time.min, tzinfo=timezone.utc)
        end_dt = datetime.combine(end_d + timedelta(days=1), time.min, tzinfo=timezone.utc)

        all_tasks = list(
            (await db.execute(select(Task).where(Task.user_id == user.id, Task.is_archived.is_(False)))).scalars().all()
        )
        completed_week = [
            t
            for t in all_tasks
            if t.status == "completed" and t.completed_at and start_dt <= t.completed_at <= end_dt
        ]
        incomplete = [t for t in all_tasks if t.status in ("todo", "in_progress", "blocked")]
        overdue = [
            t
            for t in incomplete
            if t.due_date and (t.due_date if t.due_date.tzinfo else t.due_date.replace(tzinfo=timezone.utc)) < end_dt
        ]

        goals = list(
            (await db.execute(select(Goal).where(Goal.user_id == user.id).options(selectinload(Goal.milestones))))
            .scalars()
            .all()
        )
        projects = list((await db.execute(select(Project).where(Project.user_id == user.id))).scalars().all())

        habits = list(
            (await db.execute(select(Habit).where(Habit.user_id == user.id, Habit.is_active.is_(True))))
            .scalars()
            .all()
        )
        habit_logs = list(
            (
                await db.execute(
                    select(HabitLog).where(
                        HabitLog.user_id == user.id,
                        HabitLog.log_date >= start_d,
                        HabitLog.log_date <= end_d,
                    )
                )
            )
            .scalars()
            .all()
        )
        possible_habit_checkins = max(1, len(habits) * 7)
        completed_habit_checkins = sum(1 for l in habit_logs if l.completed)
        habit_consistency_pct = round((completed_habit_checkins / possible_habit_checkins) * 100.0, 1) if habits else None

        focus_sessions = list(
            (
                await db.execute(
                    select(FocusSession).where(
                        FocusSession.user_id == user.id,
                        FocusSession.status == "completed",
                        FocusSession.started_at >= start_dt,
                        FocusSession.started_at <= end_dt,
                    )
                )
            )
            .scalars()
            .all()
        )
        focus_minutes = sum(max(1, round(fs.elapsed_seconds / 60)) for fs in focus_sessions)

        auto_logs = list(
            (
                await db.execute(
                    select(AutomationTriggerLog).where(
                        AutomationTriggerLog.user_id == user.id,
                        AutomationTriggerLog.executed_at >= start_dt,
                        AutomationTriggerLog.executed_at <= end_dt,
                    )
                )
            )
            .scalars()
            .all()
        )
        tx_plans = list(
            (
                await db.execute(
                    select(TransactionPlan).where(
                        TransactionPlan.user_id == user.id,
                        TransactionPlan.created_at >= start_dt,
                        TransactionPlan.created_at <= end_dt,
                    )
                )
            )
            .scalars()
            .all()
        )

        # Planned vs actual task minutes (for tasks with tracked actual_minutes > 0)
        measured_tasks = [t for t in all_tasks if (t.actual_minutes or 0) > 0]
        planned_min = sum(t.estimated_minutes for t in measured_tasks)
        actual_min = sum(t.actual_minutes for t in measured_tasks)

        # Daily time series (real counts only)
        daily_series = []
        for off in range(7):
            d = start_d + timedelta(days=off)
            c_day = sum(
                1
                for t in completed_week
                if t.completed_at and t.completed_at.date() == d
            )
            f_day = sum(
                max(1, round(fs.elapsed_seconds / 60))
                for fs in focus_sessions
                if fs.started_at.date() == d
            )
            daily_series.append({
                "date": d.isoformat(),
                "day": d.strftime("%a"),
                "tasks_completed": c_day,
                "focus_minutes": f_day,
            })

        # Evidence-based behavioral patterns (strictly gated by minimum sample size >= 3)
        patterns: List[Dict[str, Any]] = []
        underestimated = [t for t in measured_tasks if t.actual_minutes > t.estimated_minutes * 1.25]
        if len(measured_tasks) >= 3 and len(underestimated) >= 2:
            ratio = round((actual_min / max(1, planned_min)), 2)
            patterns.append({
                "pattern": "underestimated_durations",
                "title": "Tasks consistently take longer than estimated",
                "evidence": f"{len(underestimated)} of {len(measured_tasks)} measured tasks exceeded estimate by >25% (avg ratio {ratio}x).",
                "confidence": "medium" if len(measured_tasks) < 6 else "high",
            })

        aging = [t for t in incomplete if t.created_at and (end_dt - t.created_at).days >= 10]
        if len(aging) >= 3:
            patterns.append({
                "pattern": "postponed_tasks",
                "title": "Repeatedly deferred backlog cluster",
                "evidence": f"{len(aging)} open tasks have remained uncompleted for 10+ days.",
                "confidence": "high",
            })

        if len(habits) >= 1 and habit_consistency_pct is not None and len(habit_logs) >= 3:
            patterns.append({
                "pattern": "habit_consistency",
                "title": f"Habit adherence at {habit_consistency_pct}% this week",
                "evidence": f"{completed_habit_checkins} completed check-ins across {len(habits)} active habit(s).",
                "confidence": "high",
            })

        # Actionable recommendations
        recommendations: List[Dict[str, Any]] = []
        if overdue:
            recommendations.append({
                "action": "reschedule_overdue",
                "title": f"Triage {len(overdue)} overdue task(s)",
                "detail": "Move stalled items into next week's capacity or archive no-longer-relevant tasks.",
                "status": "pending",
            })
        if goals:
            stalled_goals = [g for g in goals if g.status == "active" and g.progress_percent < 40]
            if stalled_goals:
                recommendations.append({
                    "action": "focus_goal",
                    "title": f"Allocate dedicated focus blocks to '{stalled_goals[0].title}'",
                    "detail": f"Currently at {stalled_goals[0].progress_percent}% progress.",
                    "status": "pending",
                })
        recommendations.append({
            "action": "generate_next_week_plan",
            "title": "Generate constraint-aware plan for next 7 days",
            "detail": "Schedules highest priority tasks around your working hours and locked meetings.",
            "status": "pending",
        })

        metrics_json = {
            "completed_tasks": len(completed_week),
            "incomplete_tasks": len(incomplete),
            "overdue_tasks": len(overdue),
            "active_goals": len([g for g in goals if g.status == "active"]),
            "avg_goal_progress": round(sum(g.progress_percent for g in goals) / len(goals), 1) if goals else 0.0,
            "active_projects": len([p for p in projects if p.status == "active"]),
            "habit_consistency_percent": habit_consistency_pct,
            "planned_minutes": planned_min,
            "actual_minutes": actual_min,
            "focus_minutes": focus_minutes,
            "focus_sessions_count": len(focus_sessions),
            "automation_runs": len(auto_logs),
            "automation_failures": sum(1 for l in auto_logs if l.status in ("failed", "dead_letter")),
            "ai_plans_created": len(tx_plans),
            "ai_plans_verified": sum(1 for p in tx_plans if p.status == "VERIFIED"),
            "daily_series": daily_series,
        }

        existing = (
            await db.execute(
                select(WeeklyReview).where(
                    WeeklyReview.user_id == user.id,
                    WeeklyReview.week_start == start_d,
                )
            )
        ).scalar_one_or_none()
        if existing:
            existing.week_end = end_d
            existing.metrics_json = metrics_json
            existing.patterns_json = patterns
            existing.recommendations_json = recommendations
            review = existing
        else:
            review = WeeklyReview(
                user_id=user.id,
                week_start=start_d,
                week_end=end_d,
                metrics_json=metrics_json,
                patterns_json=patterns,
                recommendations_json=recommendations,
                status="draft",
            )
            db.add(review)
        await db.commit()
        await db.refresh(review)
        return review

    @classmethod
    async def apply_next_week_plan(cls, db: AsyncSession, user: User, review: WeeklyReview) -> Dict[str, Any]:
        next_monday = review.week_end + timedelta(days=1)
        plan = await PlannerService.generate_plan(
            db=db,
            user=user,
            start_date=next_monday,
            horizon_days=7,
            persist_daily_plan=True,
        )
        review.status = "applied"
        review.applied_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(review)
        return {"review_id": str(review.id), "next_week_plan": plan}
