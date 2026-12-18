import uuid
from datetime import date
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services.planner_service import PlannerService

router = APIRouter(prefix="/planner", tags=["Constraint-Aware Adaptive Planner"])


class GeneratePlanRequest(BaseModel):
    plan_date: Optional[date] = None
    horizon_days: int = Field(default=1, ge=1, le=7)
    break_minutes: int = Field(default=10, ge=0, le=60)
    preferred_focus_period: str = Field(default="any", pattern="^(any|morning|afternoon)$")


class ReplanRequest(BaseModel):
    target_date: Optional[date] = None


@router.get("/plan", response_model=Dict[str, Any])
async def preview_current_plan(
    plan_date: Optional[date] = Query(default=None),
    horizon_days: int = Query(default=1, ge=1, le=7),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlannerService.generate_plan(
        db=db,
        user=current_user,
        start_date=plan_date,
        horizon_days=horizon_days,
        persist_daily_plan=False,
    )


@router.post("/generate", response_model=Dict[str, Any])
async def generate_persistent_plan(
    payload: GeneratePlanRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlannerService.generate_plan(
        db=db,
        user=current_user,
        start_date=payload.plan_date,
        horizon_days=payload.horizon_days,
        break_minutes=payload.break_minutes,
        preferred_focus_period=payload.preferred_focus_period,
        persist_daily_plan=True,
    )


@router.post("/{plan_id}/apply", response_model=Dict[str, Any])
async def apply_daily_plan(
    plan_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await PlannerService.apply_plan(db, current_user, plan_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/replan", response_model=Dict[str, Any])
async def trigger_adaptive_replan(
    payload: ReplanRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlannerService.adaptive_replan(db, current_user, target_date=payload.target_date)
