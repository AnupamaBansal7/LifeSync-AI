from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid
from pydantic import BaseModel, Field

EntityType = Literal[
    "task",
    "goal",
    "project",
    "habit",
    "calendar_event",
    "knowledge",
    "reminder",
    "note",
]

InboxStatus = Literal[
    "unprocessed",
    "processing",
    "needs_clarification",
    "ready_for_review",
    "converted",
    "archived",
    "failed",
]


class ExtractedInboxFields(BaseModel):
    proposed_entity_type: EntityType = "task"
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    deadline_iso: Optional[str] = None
    estimated_minutes: Optional[int] = Field(default=None, ge=5, le=1440)
    project_id: Optional[str] = None
    goal_id: Optional[str] = None
    role_context: str = "personal"
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    supporting_context: Optional[str] = None
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    ambiguities: List[str] = Field(default_factory=list)
    classified_by: str = "deterministic"


class InboxCaptureCreate(BaseModel):
    raw_content: str = Field(..., min_length=1, max_length=10000)
    source: str = Field(default="web", max_length=40)
    attachments: List[Dict[str, Any]] = Field(default_factory=list)
    auto_classify: bool = True


class InboxUpdateRequest(BaseModel):
    raw_content: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    status: Optional[InboxStatus] = None
    proposed_entity_type: Optional[EntityType] = None
    extracted_payload: Optional[Dict[str, Any]] = None


class InboxConvertRequest(BaseModel):
    entity_type: Optional[EntityType] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    deadline_iso: Optional[str] = None
    estimated_minutes: Optional[int] = Field(default=None, ge=5, le=1440)
    project_id: Optional[uuid.UUID] = None
    goal_id: Optional[uuid.UUID] = None
    role_context: Optional[str] = None
    priority: Optional[Literal["low", "medium", "high", "urgent"]] = None
    start_time_iso: Optional[str] = None
    end_time_iso: Optional[str] = None
    frequency: Optional[str] = "daily"


class InboxItemOut(BaseModel):
    id: uuid.UUID
    raw_content: str
    source: str
    attachments: List[Dict[str, Any]]
    status: str
    proposed_entity_type: Optional[str] = None
    extracted_payload: Dict[str, Any]
    converted_entity_type: Optional[str] = None
    converted_entity_id: Optional[uuid.UUID] = None
    processing_history: List[Dict[str, Any]]
    last_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
