import uuid
from typing import Optional
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDTimestampMixin


class InboxItem(Base, UUIDTimestampMixin):
    __tablename__ = "inbox_items"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(40), default="web", nullable=False)
    attachments: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="unprocessed", index=True, nullable=False
    )  # unprocessed, processing, needs_clarification, ready_for_review, converted, archived, failed
    proposed_entity_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    extracted_payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    converted_entity_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    converted_entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    processing_history: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
