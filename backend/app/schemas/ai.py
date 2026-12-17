import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: Optional[uuid.UUID] = None
    active_role: str = "personal"
    auto_approve_low_risk: bool = False
    screen_context: Optional[Dict[str, Any]] = None


class ScreenAnalysisRequest(BaseModel):
    image_data: str
    query: Optional[str] = "Analyze this screen and tell me what actions I should take."
    active_role: str = "personal"


class ScreenAnalysisResponse(BaseModel):
    analysis: str
    detected_elements: List[str] = []
    suggested_actions: List[str] = []
    agent_name: str = "ScreenAssistanceAgent"
    confidence_score: float = 0.95



class ExecutionStepOut(BaseModel):
    id: uuid.UUID
    step_order: int
    agent_name: str
    tool_name: Optional[str]
    input_summary: Dict[str, Any]
    output_summary: Dict[str, Any]
    status: str

    model_config = {"from_attributes": True}


class ActionApprovalOut(BaseModel):
    id: uuid.UUID
    agent_run_id: uuid.UUID
    agent_name: str
    tool_name: str
    action_summary: str
    tool_arguments: Dict[str, Any]
    status: str
    execution_result: Dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")


class AgentChatResponse(BaseModel):
    conversation_id: uuid.UUID
    agent_run_id: uuid.UUID
    detected_intent: str
    status: str
    reply: str
    steps: List[ExecutionStepOut] = []
    pending_approvals: List[ActionApprovalOut] = []
    latency_ms: Optional[int] = None
    transaction_plan: Optional[Dict[str, Any]] = None
    clarification_card: Optional[Dict[str, Any]] = None
    spoken_reply: Optional[str] = None
    agent_trace: Optional[List[Dict[str, Any]]] = None


class AgentGreetingResponse(BaseModel):
    greeting_text: str
    user_name: str
    pending_tasks_count: int
    next_event: Optional[str] = None
    quick_suggestions: List[str] = []


class MemoryCreate(BaseModel):
    category: str = Field(default="preference", pattern="^(preference|goal|responsibility|decision|academic|work|note|episodic|behavioral)$")
    role_context: str = "personal"
    content: str = Field(min_length=3, max_length=2000)
    importance_score: float = Field(default=0.7, ge=0.0, le=1.0)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    is_verified: bool = True
    consent_for_training: bool = False


class MemoryUpdate(BaseModel):
    content: Optional[str] = Field(default=None, min_length=3, max_length=2000)
    category: Optional[str] = Field(default=None, pattern="^(preference|goal|responsibility|decision|academic|work|note|episodic|behavioral)$")
    importance_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    is_verified: Optional[bool] = None


class MemoryOut(BaseModel):
    id: uuid.UUID
    category: str
    role_context: str
    content: str
    importance_score: float
    confidence: float = 0.85
    is_verified: bool = True
    source: str
    consent_for_training: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class KnowledgeIngestRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    role_context: str = "personal"
    project_id: Optional[uuid.UUID] = None
    content: str = Field(min_length=10)


class KnowledgeDocOut(BaseModel):
    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    title: str
    role_context: str
    chunk_index: int
    content: str
    metadata_json: Dict[str, Any] = {}
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationCreate(BaseModel):
    title: str = Field(default="New Session", min_length=1, max_length=255)
    active_role: str = "personal"
    context_entity_type: Optional[str] = None
    context_entity_id: Optional[uuid.UUID] = None


class ConversationUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    is_archived: Optional[bool] = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    active_role: str
    is_archived: bool = False
    context_entity_type: Optional[str] = None
    context_entity_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MessageOut(BaseModel):
    id: uuid.UUID
    sender: str
    content: str
    agent_run_id: Optional[uuid.UUID]
    structured_payload: Dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}