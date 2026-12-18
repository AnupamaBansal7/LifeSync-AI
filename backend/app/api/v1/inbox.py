import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import assert_owned_or_404
from app.db.session import get_db
from app.models.inbox import InboxItem
from app.models.user import User
from app.schemas.inbox import (
    InboxCaptureCreate,
    InboxConvertRequest,
    InboxItemOut,
    InboxUpdateRequest,
)
from app.services.inbox_service import InboxService

router = APIRouter(prefix="/inbox", tags=["Universal Life Inbox"])


@router.get("", response_model=List[InboxItemOut])
async def list_inbox_items(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InboxItem).where(InboxItem.user_id == current_user.id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(InboxItem.status == status_filter)
    stmt = stmt.order_by(InboxItem.created_at.desc()).limit(limit)
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.post("", response_model=InboxItemOut, status_code=status.HTTP_201_CREATED)
async def capture_inbox_item(
    payload: InboxCaptureCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await InboxService.capture(db, current_user, payload)


@router.get("/{item_id}", response_model=InboxItemOut)
async def get_inbox_item(
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await assert_owned_or_404(db, InboxItem, item_id, current_user.id, "Inbox item not found")


@router.post("/{item_id}/classify", response_model=InboxItemOut)
async def classify_inbox_item(
    item_id: uuid.UUID,
    force_llm_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    item = await assert_owned_or_404(db, InboxItem, item_id, current_user.id, "Inbox item not found")
    return await InboxService.classify_item(db, current_user, item, force_llm_only=force_llm_only)


@router.patch("/{item_id}", response_model=InboxItemOut)
async def update_inbox_item(
    item_id: uuid.UUID,
    payload: InboxUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    item = await assert_owned_or_404(db, InboxItem, item_id, current_user.id, "Inbox item not found")
    return await InboxService.update_item(db, item, payload)


@router.post("/{item_id}/convert", response_model=Dict[str, Any])
async def convert_inbox_item(
    item_id: uuid.UUID,
    payload: InboxConvertRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    item = await assert_owned_or_404(db, InboxItem, item_id, current_user.id, "Inbox item not found")
    if item.status == "archived":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot convert an archived inbox item")
    already_converted, entity_type, entity_id, updated_item = await InboxService.convert_item(
        db, current_user, item, payload
    )
    return {
        "already_converted": already_converted,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "item": InboxItemOut.model_validate(updated_item).model_dump(mode="json"),
    }


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_inbox_item(
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    item = await assert_owned_or_404(db, InboxItem, item_id, current_user.id, "Inbox item not found")
    await db.delete(item)
    await db.commit()
