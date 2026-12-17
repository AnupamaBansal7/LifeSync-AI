import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import assert_optional_fk_owned, assert_owned_or_404
from app.db.session import get_db
from app.models.calendar import CalendarEvent
from app.models.focus import FocusSession
from app.models.productivity import Goal, Project, Task, TaskHistory
from app.models.user import User
from app.services.domain_events import DomainEventBus

router = APIRouter(prefix="/focus", tags=["Focus Sessions"])


class FocusStartRequest(BaseModel):
    task_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    goal_id: Optional[uuid.UUID] = None
    planned_minutes: int = Field(default=25, ge=5, le=240)
    break_minutes: int = Field(default=5, ge=0, le=60)
    notes: Optional[str] = None


class FocusUpdateRequest(BaseModel):
    action: Optional[str] = Field(default=None, pattern="^(pause|resume|abandon|distraction)$")
    elapsed_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    distraction_note: Optional[str] = Field(default=None, max_length=255)
    notes: Optional[str] = None


class FocusCompleteRequest(BaseModel):
    elapsed_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    mark_task_completed: bool = False
    notes: Optional[str] = None


class FocusSessionOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    task_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    goal_id: Optional[uuid.UUID] = None
    planned_minutes: int
    break_minutes: int
    elapsed_seconds: int
    status: str
    started_at: datetime
    paused_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    distractions: List[Dict[str, Any]] = []
    notes: Optional[str] = None
    calendar_event_id: Optional[uuid.UUID] = None

    model_config = {"from_attributes": True}


@router.get("/sessions", response_model=List[FocusSessionOut])
async def list_focus_sessions(
    limit: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(FocusSession)
        .where(FocusSession.user_id == current_user.id)
        .order_by(FocusSession.started_at.desc())
        .limit(limit)
    )
    return list(res.scalars().all())


@router.post("/sessions", response_model=FocusSessionOut, status_code=status.HTTP_201_CREATED)
async def start_focus_session(
    payload: FocusStartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await assert_optional_fk_owned(db, Task, payload.task_id, current_user.id, "task_id")
    await assert_optional_fk_owned(db, Project, payload.project_id, current_user.id, "project_id")
    await assert_optional_fk_owned(db, Goal, payload.goal_id, current_user.id, "goal_id")

    task = None
    if payload.task_id:
        task = await assert_owned_or_404(db, Task, payload.task_id, current_user.id, "Task not found")

    session = FocusSession(
        user_id=current_user.id,
        task_id=payload.task_id,
        project_id=payload.project_id or (task.project_id if task else None),
        goal_id=payload.goal_id or (task.goal_id if task else None),
        planned_minutes=payload.planned_minutes,
        break_minutes=payload.break_minutes,
        elapsed_seconds=0,
        status="running",
        started_at=datetime.now(timezone.utc),
        distractions=[],
        notes=payload.notes,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


@router.patch("/sessions/{session_id}", response_model=FocusSessionOut)
async def update_focus_session(
    session_id: uuid.UUID,
    payload: FocusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await assert_owned_or_404(db, FocusSession, session_id, current_user.id, "Focus session not found")
    if session.status in ("completed", "abandoned"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Focus session is already closed")

    now = datetime.now(timezone.utc)
    if payload.elapsed_seconds is not None:
        session.elapsed_seconds = max(session.elapsed_seconds, payload.elapsed_seconds)
    if payload.notes is not None:
        session.notes = payload.notes

    if payload.action == "pause" and session.status == "running":
        session.status = "paused"
        session.paused_at = now
    elif payload.action == "resume" and session.status == "paused":
        session.status = "running"
        session.paused_at = None
    elif payload.action == "abandon":
        session.status = "abandoned"
        session.ended_at = now
    elif payload.action == "distraction" and payload.distraction_note:
        d_list = list(session.distractions or [])
        d_list.append({"at": now.isoformat(), "note": payload.distraction_note})
        session.distractions = d_list

    await db.commit()
    await db.refresh(session)
    return session


@router.post("/sessions/{session_id}/complete", response_model=FocusSessionOut)
async def complete_focus_session(
    session_id: uuid.UUID,
    payload: FocusCompleteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await assert_owned_or_404(db, FocusSession, session_id, current_user.id, "Focus session not found")

    # Idempotency: completing an already completed session returns existing state without double-counting
    if session.status == "completed":
        return session

    now = datetime.now(timezone.utc)
    if payload.elapsed_seconds is not None:
        session.elapsed_seconds = max(session.elapsed_seconds, payload.elapsed_seconds)
    elif session.elapsed_seconds == 0:
        session.elapsed_seconds = max(60, int((now - session.started_at).total_seconds()))

    if payload.notes is not None:
        session.notes = payload.notes
    session.status = "completed"
    session.ended_at = now

    logged_minutes = max(1, round(session.elapsed_seconds / 60))
    task_title = "Deep Focus Session"

    if session.task_id:
        t_res = await db.execute(select(Task).where(Task.id == session.task_id, Task.user_id == current_user.id))
        task = t_res.scalar_one_or_none()
        if task:
            task_title = task.title
            task.actual_minutes = int(task.actual_minutes or 0) + logged_minutes
            if payload.mark_task_completed and task.status != "completed":
                task.status = "completed"
                task.completed_at = now
                db.add(
                    TaskHistory(
                        task_id=task.id,
                        user_id=current_user.id,
                        action="completed_via_focus",
                        changes={"actual_minutes": task.actual_minutes},
                        actor="focus_session",
                    )
                )
                await DomainEventBus.emit(
                    db,
                    current_user.id,
                    "task.completed",
                    "task",
                    task.id,
                    {
                        "goal_id": str(task.goal_id) if task.goal_id else None,
                        "project_id": str(task.project_id) if task.project_id else None,
                    },
                )

    if not session.calendar_event_id:
        ev = CalendarEvent(
            user_id=current_user.id,
            task_id=session.task_id,
            title=f"Focus Session: {task_title}"[:255],
            description=session.notes,
            event_type="time_block",
            start_time=now - timedelta(minutes=logged_minutes),
            end_time=now,
            is_locked=True,
            source="focus_session",
        )
        db.add(ev)
        await db.flush()
        session.calendar_event_id = ev.id

    await DomainEventBus.emit(
        db,
        current_user.id,
        "focus.session_completed",
        "focus_session",
        session.id,
        {
            "logged_minutes": logged_minutes,
            "task_id": str(session.task_id) if session.task_id else None,
            "project_id": str(session.project_id) if session.project_id else None,
            "goal_id": str(session.goal_id) if session.goal_id else None,
        },
    )
    await db.commit()
    await db.refresh(session)
    return session
