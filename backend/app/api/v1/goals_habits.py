import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.authorization import assert_optional_fk_owned
from app.db.session import get_db
from app.models.productivity import Goal, Habit, HabitLog, Milestone, Project
from app.models.user import User
from app.schemas.productivity import (
    GoalCreate,
    GoalOut,
    GoalUpdate,
    HabitCreate,
    HabitLogRequest,
    HabitOut,
    HabitUpdate,
    MilestoneCreate,
    MilestoneOut,
    MilestoneUpdate,
)
from app.services.domain_events import DomainEventBus

router = APIRouter(tags=["Goals & Habits"])


def _user_today(user: User) -> date:
    tz_name = user.preferences.timezone if user.preferences and user.preferences.timezone else "UTC"
    try:
        return datetime.now(ZoneInfo(tz_name)).date()
    except Exception:
        return datetime.now(timezone.utc).date()


def _serialize_habit(habit: Habit, logs: List[HabitLog], today_local: date) -> HabitOut:
    log_by_date = {l.log_date: l for l in logs}
    history: List[Dict[str, Any]] = []
    for offset in range(6, -1, -1):
        d = today_local - timedelta(days=offset)
        log = log_by_date.get(d)
        history.append({
            "date": d.isoformat(),
            "day": d.strftime("%a")[0],
            "completed": bool(log and log.completed),
            "status": log.status if log else ("unscheduled" if (habit.scheduled_weekdays and d.weekday() not in habit.scheduled_weekdays) else "pending"),
            "quantity_value": log.quantity_value if log else None,
            "is_today": d == today_local,
        })
    out = HabitOut.model_validate(habit)
    today_log = log_by_date.get(today_local)
    out.completed_today = bool(today_log and today_log.completed)
    out.recent_history = history
    return out


def _compute_habit_streak(habit: Habit, logs: List[HabitLog], today_local: date) -> int:
    log_by_date = {l.log_date: l for l in logs}
    scheduled = set(habit.scheduled_weekdays or [])
    streak = 0

    cursor = today_local
    today_log = log_by_date.get(today_local)
    if not (today_log and today_log.completed):
        # Allow skipped/rest/unscheduled today without breaking streak, or start checking from yesterday
        cursor = today_local - timedelta(days=1)

    for _ in range(365):
        log = log_by_date.get(cursor)
        if log and log.completed:
            streak += 1
        elif log and log.status in ("skipped", "rest"):
            # Preserve streak across explicit rest/skip days
            pass
        elif scheduled and cursor.weekday() not in scheduled:
            # Preserve streak across unscheduled weekdays
            pass
        else:
            break
        cursor = cursor - timedelta(days=1)
    return streak


# --- GOALS ---
@router.get("/goals", response_model=List[GoalOut])
async def list_goals(
    role_context: Optional[str] = Query(default=None),
    project_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Goal)
        .where(Goal.user_id == current_user.id)
        .options(selectinload(Goal.milestones))
        .order_by(Goal.created_at.desc())
    )
    if role_context and role_context != "all":
        stmt = stmt.where(Goal.role_context == role_context)
    if project_id:
        stmt = stmt.where(Goal.project_id == project_id)
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.post("/goals", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
async def create_goal(
    payload: GoalCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await assert_optional_fk_owned(db, Project, payload.project_id, current_user.id, "project_id")
    goal = Goal(
        user_id=current_user.id,
        project_id=payload.project_id,
        title=payload.title,
        description=payload.description,
        horizon=payload.horizon,
        role_context=payload.role_context,
        category=payload.category,
        target_date=payload.target_date,
        progress_mode=payload.progress_mode,
    )
    db.add(goal)
    await db.flush()

    for idx, ms in enumerate(payload.milestones):
        db.add(
            Milestone(
                goal_id=goal.id,
                title=ms.title,
                target_date=ms.target_date,
                order_index=ms.order_index or idx,
            )
        )

    await db.commit()
    res = await db.execute(select(Goal).where(Goal.id == goal.id).options(selectinload(Goal.milestones)))
    return res.scalar_one()


@router.patch("/goals/{goal_id}", response_model=GoalOut)
async def update_goal(
    goal_id: uuid.UUID,
    payload: GoalUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Goal).where(Goal.id == goal_id, Goal.user_id == current_user.id).options(selectinload(Goal.milestones))
    )
    goal = res.scalar_one_or_none()
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "project_id" in update_data:
        await assert_optional_fk_owned(db, Project, update_data["project_id"], current_user.id, "project_id")

    for k, v in update_data.items():
        setattr(goal, k, v)
    if goal.progress_mode == "auto":
        await DomainEventBus.recompute_goal_progress(db, goal.id)
    await db.commit()
    res2 = await db.execute(select(Goal).where(Goal.id == goal.id).options(selectinload(Goal.milestones)))
    return res2.scalar_one()


@router.post("/goals/{goal_id}/milestones", response_model=MilestoneOut, status_code=status.HTTP_201_CREATED)
async def add_milestone(
    goal_id: uuid.UUID,
    payload: MilestoneCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Goal).where(Goal.id == goal_id, Goal.user_id == current_user.id).options(selectinload(Goal.milestones))
    )
    goal = res.scalar_one_or_none()
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")

    ms = Milestone(goal_id=goal.id, **payload.model_dump())
    db.add(ms)
    await db.flush()
    await DomainEventBus.recompute_goal_progress(db, goal.id)
    await db.commit()
    await db.refresh(ms)
    return ms


@router.patch("/milestones/{milestone_id}", response_model=MilestoneOut)
async def update_milestone(
    milestone_id: uuid.UUID,
    payload: MilestoneUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Milestone)
        .join(Goal, Milestone.goal_id == Goal.id)
        .where(Milestone.id == milestone_id, Goal.user_id == current_user.id)
    )
    ms = res.scalar_one_or_none()
    if not ms:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(ms, k, v)
    await db.flush()

    await DomainEventBus.emit(
        db,
        current_user.id,
        "milestone.completed" if ms.is_completed else "goal.progress_updated",
        "milestone",
        ms.id,
        {"goal_id": str(ms.goal_id)},
    )
    await db.commit()
    await db.refresh(ms)
    return ms


# --- HABITS ---
@router.get("/habits", response_model=List[HabitOut])
async def list_habits(
    role_context: Optional[str] = Query(default=None),
    goal_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    today_local = _user_today(current_user)
    window_start = today_local - timedelta(days=7)
    stmt = (
        select(Habit)
        .where(Habit.user_id == current_user.id, Habit.is_active.is_(True))
        .options(selectinload(Habit.logs))
    )
    if role_context and role_context != "all":
        stmt = stmt.where(Habit.role_context == role_context)
    if goal_id:
        stmt = stmt.where(Habit.goal_id == goal_id)
    habits = list((await db.execute(stmt.order_by(Habit.created_at.desc()))).scalars().all())
    return [
        _serialize_habit(h, [l for l in h.logs if l.log_date >= window_start], today_local)
        for h in habits
    ]


@router.post("/habits", response_model=HabitOut, status_code=status.HTTP_201_CREATED)
async def create_habit(
    payload: HabitCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await assert_optional_fk_owned(db, Goal, payload.goal_id, current_user.id, "goal_id")
    today_local = _user_today(current_user)
    habit = Habit(user_id=current_user.id, **payload.model_dump())
    db.add(habit)
    await db.commit()
    await db.refresh(habit)
    return _serialize_habit(habit, [], today_local)


@router.patch("/habits/{habit_id}", response_model=HabitOut)
async def update_habit(
    habit_id: uuid.UUID,
    payload: HabitUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Habit).where(Habit.id == habit_id, Habit.user_id == current_user.id).options(selectinload(Habit.logs))
    )
    habit = res.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Habit not found")
    update_data = payload.model_dump(exclude_unset=True)
    if "goal_id" in update_data:
        await assert_optional_fk_owned(db, Goal, update_data["goal_id"], current_user.id, "goal_id")
    for k, v in update_data.items():
        setattr(habit, k, v)
    await db.commit()
    await db.refresh(habit)
    today_local = _user_today(current_user)
    return _serialize_habit(habit, list(habit.logs), today_local)


@router.post("/habits/{habit_id}/log", response_model=HabitOut)
async def log_habit_checkin(
    habit_id: uuid.UUID,
    payload: HabitLogRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Habit).where(Habit.id == habit_id, Habit.user_id == current_user.id))
    habit = res.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Habit not found")

    today_local = _user_today(current_user)
    target_date = payload.log_date or today_local
    log_status = payload.status or ("completed" if payload.completed else "skipped")
    is_completed = payload.completed if payload.status is None else (payload.status == "completed")

    log_res = await db.execute(
        select(HabitLog).where(HabitLog.habit_id == habit.id, HabitLog.log_date == target_date)
    )
    existing_log = log_res.scalar_one_or_none()
    if existing_log:
        existing_log.completed = is_completed
        existing_log.status = log_status
        existing_log.quantity_value = payload.quantity_value
        existing_log.notes = payload.notes
    else:
        db.add(
            HabitLog(
                habit_id=habit.id,
                user_id=current_user.id,
                log_date=target_date,
                completed=is_completed,
                status=log_status,
                quantity_value=payload.quantity_value,
                notes=payload.notes,
            )
        )

    await db.flush()
    all_logs_res = await db.execute(
        select(HabitLog).where(HabitLog.habit_id == habit.id).order_by(HabitLog.log_date.desc())
    )
    all_logs = list(all_logs_res.scalars().all())

    streak = _compute_habit_streak(habit, all_logs, today_local)
    habit.current_streak = streak
    habit.longest_streak = max(habit.longest_streak, streak)

    await DomainEventBus.emit(
        db,
        current_user.id,
        "habit.completed" if is_completed else "habit.missed",
        "habit",
        habit.id,
        {"log_date": target_date.isoformat(), "status": log_status, "streak": streak},
    )
    await db.commit()
    await db.refresh(habit)
    return _serialize_habit(habit, all_logs, today_local)
