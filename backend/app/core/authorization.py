from typing import Any, Optional, Type, TypeVar
from urllib.parse import urlparse
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

ModelT = TypeVar("ModelT")


async def assert_owned_or_404(
    db: AsyncSession,
    model: Type[ModelT],
    entity_id: uuid.UUID,
    user_id: uuid.UUID,
    resource_name: str = "Resource",
) -> ModelT:
    """Fetch an entity and strictly verify `entity.user_id == user_id`, else raise 404."""
    res = await db.execute(
        select(model).where(
            getattr(model, "id") == entity_id,
            getattr(model, "user_id") == user_id,
        )
    )
    obj = res.scalar_one_or_none()
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{resource_name} not found.",
        )
    return obj


async def assert_optional_fk_owned(
    db: AsyncSession,
    model: Type[Any],
    entity_id: Optional[uuid.UUID],
    user_id: uuid.UUID,
    field_name: str,
) -> Optional[Any]:
    """Validate that an optional foreign key reference belongs to the authenticated user."""
    if entity_id is None:
        return None
    res = await db.execute(
        select(model).where(
            getattr(model, "id") == entity_id,
            getattr(model, "user_id") == user_id,
        )
    )
    obj = res.scalar_one_or_none()
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Referenced {field_name} not found or not accessible.",
        )
    return obj


def is_safe_redirect_url(redirect_url: str) -> bool:
    """Ensure OAuth / auth redirect URLs match configured safe frontend/callback origins."""
    if not redirect_url:
        return False
    # Allow relative paths starting with single '/'
    if redirect_url.startswith("/") and not redirect_url.startswith("//"):
        return True
    try:
        parsed = urlparse(redirect_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return False
        origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        allowed = {o.rstrip("/").lower() for o in settings.cors_origins_list}
        allowed.add(settings.FRONTEND_URL.rstrip("/").lower())
        for cb in (settings.GOOGLE_REDIRECT_URI, settings.MICROSOFT_REDIRECT_URI):
            if cb:
                p_cb = urlparse(cb)
                if p_cb.scheme and p_cb.netloc:
                    allowed.add(f"{p_cb.scheme}://{p_cb.netloc}".lower())
        return origin in allowed
    except Exception:
        return False
