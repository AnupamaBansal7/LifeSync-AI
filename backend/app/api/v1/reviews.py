import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import assert_owned_or_404
from app.db.session import get_db
from app.models.reviews import WeeklyReview
from app.models.user import User
from app.services.context_builder import CrossDomainContextBuilder
from app.services.weekly_review_service import WeeklyReviewService

router = APIRouter(tags=["Weekly Reviews & Contextual Intelligence"])


class ReviewUpdateRequest(BaseModel):
    reflections: Optional[str] = None
    recommendations_json: Optional[List[Dict[str, Any]]] = None
    status: Optional[str] = None


class ReviewOut(BaseModel):
    id: uuid.UUID
    week_start: date
    week_end: date
    metrics_json: Dict[str, Any]
    patterns_json: List[Dict[str, Any]]
    recommendations_json: List[Dict[str, Any]]
    reflections: Optional[str] = None
    status: str
    applied_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


@router.get("/reviews", response_model=List[ReviewOut])
async def list_weekly_reviews(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(WeeklyReview).where(WeeklyReview.user_id == current_user.id).order_by(WeeklyReview.week_start.desc()).limit(12)
    )
    return list(res.scalars().all())


@router.post("/reviews/generate", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
async def generate_weekly_review(
    week_end: Optional[date] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await WeeklyReviewService.generate_review(db, current_user, week_end=week_end)


@router.patch("/reviews/{review_id}", response_model=ReviewOut)
async def update_weekly_review(
    review_id: uuid.UUID,
    payload: ReviewUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    review = await assert_owned_or_404(db, WeeklyReview, review_id, current_user.id, "Weekly review not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(review, k, v)
    await db.commit()
    await db.refresh(review)
    return review


@router.post("/reviews/{review_id}/apply-next-week", response_model=Dict[str, Any])
async def apply_review_to_next_week(
    review_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    review = await assert_owned_or_404(db, WeeklyReview, review_id, current_user.id, "Weekly review not found")
    return await WeeklyReviewService.apply_next_week_plan(db, current_user, review)


@router.get("/context/summary", response_model=Dict[str, Any])
async def get_cross_domain_context(
    scope: str = Query(default="daily", pattern="^(daily|project|goal)$"),
    entity_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if scope == "project":
        if not entity_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="entity_id is required for project scope")
        ctx = await CrossDomainContextBuilder.build_project_context(db, current_user, entity_id)
        if not ctx:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        return ctx
    if scope == "goal":
        if not entity_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="entity_id is required for goal scope")
        ctx = await CrossDomainContextBuilder.build_goal_context(db, current_user, entity_id)
        if not ctx:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
        return ctx
    return await CrossDomainContextBuilder.build_daily_planning_context(db, current_user)
