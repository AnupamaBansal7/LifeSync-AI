import uuid
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import assert_optional_fk_owned, assert_owned_or_404
from app.db.session import get_db
from app.models.calendar import CalendarEvent, DailyPlan
from app.models.productivity import Task
from app.models.user import User
from app.schemas.productivity import (
    CalendarEventCreate,
    CalendarEventOut,
    CalendarEventUpdate,
    DailyPlanOut,
)
from app.services.domain_events import DomainEventBus

router = APIRouter(prefix="/calendar", tags=["Calendar & Planning"])


@router.get("/events", response_model=List[CalendarEventOut])
async def list_events(
    role_context: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CalendarEvent).where(CalendarEvent.user_id == current_user.id)
    if role_context and role_context != "all":
        stmt = stmt.where(CalendarEvent.role_context == role_context)
    res = await db.execute(stmt.order_by(CalendarEvent.start_time.asc()))
    return list(res.scalars().all())


@router.post("/events", response_model=CalendarEventOut, status_code=status.HTTP_201_CREATED)
async def create_event(
    payload: CalendarEventCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End time must be after start time.",
        )
    await assert_optional_fk_owned(db, Task, payload.task_id, current_user.id, "task_id")

    ev = CalendarEvent(user_id=current_user.id, **payload.model_dump())
    db.add(ev)
    await db.flush()
    await DomainEventBus.emit(
        db,
        current_user.id,
        "calendar.event_created",
        "calendar_event",
        ev.id,
        {"start_time": ev.start_time.isoformat(), "end_time": ev.end_time.isoformat()},
    )
    await db.commit()
    await db.refresh(ev)
    return ev


@router.patch("/events/{event_id}", response_model=CalendarEventOut)
async def update_event(
    event_id: uuid.UUID,
    payload: CalendarEventUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ev = await assert_owned_or_404(db, CalendarEvent, event_id, current_user.id, "Event not found")
    update_data = payload.model_dump(exclude_unset=True)
    if "task_id" in update_data:
        await assert_optional_fk_owned(db, Task, update_data["task_id"], current_user.id, "task_id")

    new_start = update_data.get("start_time", ev.start_time)
    new_end = update_data.get("end_time", ev.end_time)
    if new_end <= new_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="End time must be after start time.")

    for k, v in update_data.items():
        setattr(ev, k, v)
    await DomainEventBus.emit(
        db,
        current_user.id,
        "calendar.event_updated",
        "calendar_event",
        ev.id,
        {"start_time": ev.start_time.isoformat(), "end_time": ev.end_time.isoformat()},
    )
    await db.commit()
    await db.refresh(ev)
    return ev


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ev = await assert_owned_or_404(db, CalendarEvent, event_id, current_user.id, "Event not found")
    await db.delete(ev)
    await db.commit()


@router.get("/export.ics")
async def export_calendar_ics(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(CalendarEvent).where(CalendarEvent.user_id == current_user.id).order_by(CalendarEvent.start_time.asc())
    )
    events = list(res.scalars().all())
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//LifeSync AI//Personal OS//EN",
        "CALSCALE:GREGORIAN",
    ]
    for ev in events:
        s = (ev.start_time if ev.start_time.tzinfo else ev.start_time.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        e = (ev.end_time if ev.end_time.tzinfo else ev.end_time.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        safe_summary = (ev.title or "Event").replace("\n", " ").replace(",", "\\,")
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{ev.id}@lifesync.ai",
            f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
            f"DTSTART:{s.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTEND:{e.strftime('%Y%m%dT%H%M%SZ')}",
            f"SUMMARY:{safe_summary}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return Response(
        content="\r\n".join(lines) + "\r\n",
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="lifesync-calendar.ics"'},
    )


@router.get("/daily-plans", response_model=List[DailyPlanOut])
async def list_daily_plans(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(DailyPlan).where(DailyPlan.user_id == current_user.id).order_by(DailyPlan.plan_date.desc()).limit(10)
    )
    return list(res.scalars().all())
