import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import assert_optional_fk_owned, assert_owned_or_404
from app.db.session import get_db
from app.models.calendar import CalendarEvent
from app.models.productivity import Goal, Project, Task, TaskHistory
from app.models.user import User
from app.schemas.productivity import CalendarEventOut, TaskCreate, TaskOut, TaskUpdate
from app.services.domain_events import DomainEventBus

router = APIRouter(prefix="/tasks", tags=["Tasks"])


async def _assert_no_circular_dependency(
    db: AsyncSession,
    user_id: uuid.UUID,
    task_id: Optional[uuid.UUID],
    depends_on_id: Optional[uuid.UUID],
) -> None:
    if not depends_on_id:
        return
    if task_id and depends_on_id == task_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Circular task dependency detected: a task cannot depend on itself.",
        )
    visited = {task_id} if task_id else set()
    cursor: Optional[uuid.UUID] = depends_on_id
    while cursor is not None:
        if cursor in visited:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Circular task dependency detected across task chain.",
            )
        visited.add(cursor)
        res = await db.execute(select(Task.depends_on_id).where(Task.id == cursor, Task.user_id == user_id))
        cursor = res.scalar_one_or_none()


class BulkTaskRequest(BaseModel):
    task_ids: List[uuid.UUID] = Field(..., min_length=1, max_length=100)
    action: str = Field(..., pattern="^(complete|reopen|archive|restore|delete)$")


class ScheduleTaskRequest(BaseModel):
    start_time: datetime
    end_time: Optional[datetime] = None
    is_locked: bool = False


@router.get("", response_model=List[TaskOut])
async def list_tasks(
    role_context: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = Query(default=None),
    project_id: Optional[uuid.UUID] = Query(default=None),
    goal_id: Optional[uuid.UUID] = Query(default=None),
    include_archived: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Task).where(Task.user_id == current_user.id)
    if not include_archived:
        stmt = stmt.where(Task.is_archived.is_(False))
    if role_context and role_context != "all":
        stmt = stmt.where(Task.role_context == role_context)
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    if goal_id:
        stmt = stmt.where(Task.goal_id == goal_id)
    if search:
        stmt = stmt.where(Task.title.ilike(f"%{search.strip()}%"))

    res = await db.execute(stmt.order_by(Task.created_at.desc()))
    return list(res.scalars().all())


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await assert_optional_fk_owned(db, Project, payload.project_id, current_user.id, "project_id")
    await assert_optional_fk_owned(db, Goal, payload.goal_id, current_user.id, "goal_id")
    await assert_optional_fk_owned(db, Task, payload.parent_task_id, current_user.id, "parent_task_id")
    await assert_optional_fk_owned(db, Task, payload.depends_on_id, current_user.id, "depends_on_id")
    await _assert_no_circular_dependency(db, current_user.id, None, payload.depends_on_id)

    task = Task(user_id=current_user.id, **payload.model_dump())
    db.add(task)
    await db.flush()

    db.add(
        TaskHistory(
            task_id=task.id,
            user_id=current_user.id,
            action="created",
            changes={"title": task.title, "priority": task.priority},
            actor="user",
        )
    )
    await DomainEventBus.emit(
        db,
        current_user.id,
        "task.created",
        "task",
        task.id,
        {"goal_id": str(task.goal_id) if task.goal_id else None, "project_id": str(task.project_id) if task.project_id else None},
    )
    await db.commit()
    await db.refresh(task)
    return task


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task = await assert_owned_or_404(db, Task, task_id, current_user.id, "Task not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "project_id" in update_data:
        await assert_optional_fk_owned(db, Project, update_data["project_id"], current_user.id, "project_id")
    if "goal_id" in update_data:
        await assert_optional_fk_owned(db, Goal, update_data["goal_id"], current_user.id, "goal_id")
    if "depends_on_id" in update_data:
        await assert_optional_fk_owned(db, Task, update_data["depends_on_id"], current_user.id, "depends_on_id")
        await _assert_no_circular_dependency(db, current_user.id, task.id, update_data["depends_on_id"])

    prev_status = task.status
    prev_goal_id = task.goal_id
    changes = {}
    for k, v in update_data.items():
        if getattr(task, k) != v:
            changes[k] = {"from": str(getattr(task, k)), "to": str(v)}
            setattr(task, k, v)

    if update_data.get("status") == "completed" and prev_status != "completed":
        task.completed_at = datetime.now(timezone.utc)
    elif update_data.get("status") and update_data.get("status") != "completed":
        task.completed_at = None

    if changes:
        db.add(
            TaskHistory(
                task_id=task.id,
                user_id=current_user.id,
                action="status_changed" if "status" in changes else "updated",
                changes=changes,
                actor="user",
            )
        )

    event_name = "task.completed" if task.status == "completed" and prev_status != "completed" else "task.updated"
    target_goal = task.goal_id or prev_goal_id
    await DomainEventBus.emit(
        db,
        current_user.id,
        event_name,
        "task",
        task.id,
        {
            "goal_id": str(target_goal) if target_goal else None,
            "project_id": str(task.project_id) if task.project_id else None,
        },
    )

    await db.commit()
    await db.refresh(task)
    return task


@router.post("/{task_id}/restore", response_model=TaskOut)
async def restore_task(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task = await assert_owned_or_404(db, Task, task_id, current_user.id, "Task not found")
    task.is_archived = False
    await db.commit()
    await db.refresh(task)
    return task


@router.post("/{task_id}/schedule", response_model=CalendarEventOut, status_code=status.HTTP_201_CREATED)
async def schedule_task_block(
    task_id: uuid.UUID,
    payload: ScheduleTaskRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task = await assert_owned_or_404(db, Task, task_id, current_user.id, "Task not found")
    start_dt = payload.start_time if payload.start_time.tzinfo else payload.start_time.replace(tzinfo=timezone.utc)
    end_dt = (
        (payload.end_time if payload.end_time.tzinfo else payload.end_time.replace(tzinfo=timezone.utc))
        if payload.end_time
        else start_dt + timedelta(minutes=max(15, task.estimated_minutes or 30))
    )
    if end_dt <= start_dt:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="End time must be after start time")

    ev = CalendarEvent(
        user_id=current_user.id,
        task_id=task.id,
        title=f"Focus: {task.title}"[:255],
        role_context=task.role_context,
        event_type="time_block",
        start_time=start_dt,
        end_time=end_dt,
        is_locked=payload.is_locked,
        source="task_block",
    )
    db.add(ev)
    await db.flush()
    await DomainEventBus.emit(
        db,
        current_user.id,
        "task.scheduled",
        "task",
        task.id,
        {"calendar_event_id": str(ev.id), "start_time": start_dt.isoformat()},
    )
    await db.commit()
    await db.refresh(ev)
    return ev


@router.post("/bulk")
async def bulk_task_action(
    payload: BulkTaskRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Task).where(Task.user_id == current_user.id, Task.id.in_(payload.task_ids))
    )
    tasks = list(res.scalars().all())
    affected = 0
    for t in tasks:
        affected += 1
        if payload.action == "complete":
            t.status = "completed"
            t.completed_at = datetime.now(timezone.utc)
            await DomainEventBus.emit(
                db,
                current_user.id,
                "task.completed",
                "task",
                t.id,
                {"goal_id": str(t.goal_id) if t.goal_id else None, "project_id": str(t.project_id) if t.project_id else None},
            )
        elif payload.action == "reopen":
            t.status = "todo"
            t.completed_at = None
        elif payload.action == "archive":
            t.is_archived = True
        elif payload.action == "restore":
            t.is_archived = False
        elif payload.action == "delete":
            await db.delete(t)
    await db.commit()
    return {"action": payload.action, "affected": affected}


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task = await assert_owned_or_404(db, Task, task_id, current_user.id, "Task not found")
    await db.delete(task)
    await db.commit()
