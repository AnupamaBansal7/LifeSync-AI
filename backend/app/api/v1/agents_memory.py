import asyncio
import json
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.memory_service import retrieve_relevant_memories, store_memory
from app.ai.memory.rag_service import delete_knowledge_document, ingest_document, retrieve_context_for_query
from app.ai.orchestrator import execute_approved_tool, run_multi_agent_pipeline
from app.api.deps import get_current_user
from app.core.authorization import assert_optional_fk_owned, assert_owned_or_404
from app.core.config import settings
from app.db.session import get_db
from app.models.ai_system import ActionApproval, AgentRun, Conversation, KnowledgeDocument, Memory, Message
from app.models.productivity import Project
from app.models.user import User, UserPreference
from app.schemas.ai import (
    ActionApprovalOut,
    AgentChatRequest,
    AgentChatResponse,
    ApprovalDecisionRequest,
    ConversationCreate,
    ConversationOut,
    ConversationUpdate,
    ExecutionStepOut,
    KnowledgeDocOut,
    KnowledgeIngestRequest,
    MemoryCreate,
    MemoryOut,
    MemoryUpdate,
    MessageOut,
    ScreenAnalysisRequest,
    ScreenAnalysisResponse,
)

router = APIRouter(tags=["Multi-Agent AI, Memory & RAG"])


@router.post("/agents/chat", response_model=AgentChatResponse)
async def chat_with_agents(
    payload: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv, run, steps, approvals = await run_multi_agent_pipeline(
        db=db,
        user=current_user,
        user_message=payload.message,
        conversation_id=payload.conversation_id,
        active_role=payload.active_role,
        auto_approve_low_risk=payload.auto_approve_low_risk,
        screen_context=payload.screen_context,
    )
    plan_dict = getattr(run, "transaction_plan", None)
    card_dict = getattr(run, "clarification_card", None)
    spoken_reply = getattr(run, "spoken_reply", None)
    agent_trace = getattr(run, "agent_trace", None)
    return AgentChatResponse(
        conversation_id=conv.id,
        agent_run_id=run.id,
        detected_intent=run.detected_intent,
        status=run.status,
        reply=run.final_response or "",
        steps=[ExecutionStepOut.model_validate(s) for s in steps],
        pending_approvals=[ActionApprovalOut.model_validate(a) for a in approvals],
        latency_ms=run.latency_ms,
        transaction_plan=plan_dict,
        clarification_card=card_dict,
        spoken_reply=spoken_reply,
        agent_trace=agent_trace,
    )


@router.post("/agents/chat/stream")
async def stream_chat_with_agents(
    payload: AgentChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """SSE streaming endpoint for persistent assistant turns with client abort detection."""
    conv, run, steps, approvals = await run_multi_agent_pipeline(
        db=db,
        user=current_user,
        user_message=payload.message,
        conversation_id=payload.conversation_id,
        active_role=payload.active_role,
        auto_approve_low_risk=payload.auto_approve_low_risk,
        screen_context=payload.screen_context,
    )
    response_payload = AgentChatResponse(
        conversation_id=conv.id,
        agent_run_id=run.id,
        detected_intent=run.detected_intent,
        status=run.status,
        reply=run.final_response or "",
        steps=[ExecutionStepOut.model_validate(s) for s in steps],
        pending_approvals=[ActionApprovalOut.model_validate(a) for a in approvals],
        latency_ms=run.latency_ms,
        transaction_plan=getattr(run, "transaction_plan", None),
        clarification_card=getattr(run, "clarification_card", None),
        spoken_reply=getattr(run, "spoken_reply", None),
        agent_trace=getattr(run, "agent_trace", None),
    ).model_dump(mode="json")

    async def event_generator():
        yield f"data: {json.dumps({'type': 'meta', 'conversation_id': str(conv.id), 'agent_run_id': str(run.id)})}\n\n"
        words = (response_payload["reply"] or "").split(" ")
        chunk_size = 6
        for i in range(0, len(words), chunk_size):
            if await request.is_disconnected():
                return
            piece = (" " if i > 0 else "") + " ".join(words[i : i + chunk_size])
            yield f"data: {json.dumps({'type': 'delta', 'chunk': piece})}\n\n"
            await asyncio.sleep(0.01)
        yield f"data: {json.dumps({'type': 'done', 'payload': response_payload})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/agents/screen-analysis", response_model=ScreenAnalysisResponse)
async def analyze_screen_frame(
    payload: ScreenAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.ai.tools import get_tool
    tool = get_tool("analyze_screen_frame")
    result = await tool.execute(
        db=db,
        user_id=current_user.id,
        args={
            "image_data": payload.image_data,
            "query": payload.query,
            "active_role": payload.active_role,
        },
    )
    return ScreenAnalysisResponse(
        analysis=result.get("analysis", "Screen frame analyzed."),
        detected_elements=result.get("detected_elements", []),
        suggested_actions=result.get("suggested_actions", []),
        agent_name="ScreenAssistanceAgent",
        confidence_score=0.96,
    )



@router.get("/agents/conversations", response_model=List[ConversationOut])
async def list_conversations(
    q: Optional[str] = Query(default=None),
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Conversation).where(Conversation.user_id == current_user.id)
    if not include_archived:
        stmt = stmt.where(Conversation.is_archived.is_(False))
    if q and q.strip():
        stmt = stmt.where(Conversation.title.ilike(f"%{q.strip()}%"))
    res = await db.execute(stmt.order_by(Conversation.updated_at.desc()).limit(50))
    return res.scalars().all()


@router.post("/agents/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv = Conversation(
        user_id=current_user.id,
        title=payload.title.strip(),
        active_role=payload.active_role,
        context_entity_type=payload.context_entity_type,
        context_entity_id=payload.context_entity_id,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


@router.patch("/agents/conversations/{conversation_id}", response_model=ConversationOut)
async def update_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv = await assert_owned_or_404(db, Conversation, conversation_id, current_user.id, "Conversation")
    if payload.title is not None:
        conv.title = payload.title.strip()
    if payload.is_archived is not None:
        conv.is_archived = payload.is_archived
    await db.commit()
    await db.refresh(conv)
    return conv


@router.delete("/agents/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv = await assert_owned_or_404(db, Conversation, conversation_id, current_user.id, "Conversation")
    await db.delete(conv)
    await db.commit()


@router.get("/agents/conversations/{conversation_id}/messages", response_model=List[MessageOut])
async def get_conversation_messages(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await assert_owned_or_404(db, Conversation, conversation_id, current_user.id, "Conversation")
    res = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.user_id == current_user.id)
        .order_by(Message.created_at.asc())
    )
    return res.scalars().all()


@router.get("/agents/approvals", response_model=List[ActionApprovalOut])
async def list_approvals(
    status_filter: str = "pending",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ActionApproval).where(ActionApproval.user_id == current_user.id)
    if status_filter != "all":
        stmt = stmt.where(ActionApproval.status == status_filter)
    res = await db.execute(stmt.order_by(ActionApproval.created_at.desc()).limit(30))
    return res.scalars().all()


@router.post("/agents/approvals/{approval_id}/decide", response_model=ActionApprovalOut)
async def decide_action_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(ActionApproval).where(ActionApproval.id == approval_id, ActionApproval.user_id == current_user.id)
    )
    approval = res.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found")

    if payload.decision == "rejected":
        approval.status = "rejected"
        await db.commit()
        await db.refresh(approval)
        return approval

    exec_result = await execute_approved_tool(db, current_user.id, approval.tool_name, approval.tool_arguments)
    approval.status = "executed"
    approval.execution_result = exec_result

    run_res = await db.execute(select(AgentRun).where(AgentRun.id == approval.agent_run_id))
    run = run_res.scalar_one_or_none()
    if run:
        run.status = "completed"

    await db.commit()
    await db.refresh(approval)
    return approval


# --- SEMANTIC MEMORY ---
@router.get("/memory", response_model=List[MemoryOut])
async def list_memories(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Memory).where(Memory.user_id == current_user.id).order_by(Memory.created_at.desc()).limit(50)
    )
    return res.scalars().all()


@router.post("/memory", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
async def add_memory(
    payload: MemoryCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.preferences and not current_user.preferences.memory_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Memory storage is disabled in your privacy settings.",
        )
    mem = await store_memory(
        db=db,
        user_id=current_user.id,
        content=payload.content,
        category=payload.category,
        role_context=payload.role_context,
        importance_score=payload.importance_score,
        source="manual",
        consent_for_training=payload.consent_for_training,
    )
    mem.confidence = payload.confidence
    mem.is_verified = payload.is_verified
    await db.commit()
    await db.refresh(mem)
    return mem


@router.patch("/memory/{memory_id}", response_model=MemoryOut)
async def update_memory_record(
    memory_id: uuid.UUID,
    payload: MemoryUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    mem = await assert_owned_or_404(db, Memory, memory_id, current_user.id, "Memory")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(mem, k, v)
    await db.commit()
    await db.refresh(mem)
    return mem


class MemoryPreferenceRequest(BaseModel):
    memory_enabled: bool


@router.post("/memory/settings", response_model=Dict[str, Any])
async def toggle_memory_preference(
    payload: MemoryPreferenceRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(UserPreference).where(UserPreference.user_id == current_user.id))
    pref = res.scalar_one_or_none()
    if pref is None:
        pref = UserPreference(user_id=current_user.id, memory_enabled=payload.memory_enabled)
        db.add(pref)
    else:
        pref.memory_enabled = payload.memory_enabled
    await db.commit()
    return {"memory_enabled": pref.memory_enabled}


@router.get("/memory/search", response_model=List[MemoryOut])
async def semantic_search_memories(
    q: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await retrieve_relevant_memories(db, current_user.id, q, limit=6)


@router.delete("/memory/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory_record(
    memory_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    mem = await assert_owned_or_404(db, Memory, memory_id, current_user.id, "Memory")
    await db.delete(mem)
    await db.commit()


# --- RAG KNOWLEDGE BASE ---
@router.post("/knowledge/ingest", response_model=List[KnowledgeDocOut], status_code=status.HTTP_201_CREATED)
async def ingest_knowledge(
    payload: KnowledgeIngestRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    content_bytes = len(payload.content.encode("utf-8"))
    if content_bytes > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Document size ({content_bytes} bytes) exceeds maximum limit ({settings.MAX_UPLOAD_BYTES} bytes).",
        )
    await assert_optional_fk_owned(db, Project, payload.project_id, current_user.id, "project_id")
    return await ingest_document(
        db=db,
        user_id=current_user.id,
        title=payload.title,
        content=payload.content,
        role_context=payload.role_context,
        project_id=payload.project_id,
    )


@router.get("/knowledge", response_model=List[KnowledgeDocOut])
async def list_knowledge_docs(
    project_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.user_id == current_user.id)
    if project_id is not None:
        stmt = stmt.where(KnowledgeDocument.project_id == project_id)
    res = await db.execute(stmt.order_by(KnowledgeDocument.created_at.desc()).limit(60))
    return res.scalars().all()


@router.get("/knowledge/search", response_model=List[Dict[str, Any]])
async def search_knowledge_and_memory(
    q: str = Query(..., min_length=1),
    project_id: Optional[uuid.UUID] = Query(default=None),
    role_context: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    include_memories = (
        current_user.preferences.memory_enabled
        if current_user.preferences
        else True
    )
    return await retrieve_context_for_query(
        db=db,
        user_id=current_user.id,
        query=q,
        role_context=role_context,
        top_k=6,
        project_id=project_id,
        include_memories=include_memories,
    )


@router.delete("/knowledge/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_doc(
    doc_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    deleted = await delete_knowledge_document(db, current_user.id, doc_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge document not found")