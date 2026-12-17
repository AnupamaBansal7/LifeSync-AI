from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import is_safe_redirect_url
from app.core.config import settings
from app.core.security import generate_pkce_pair, sign_oauth_state, verify_oauth_state
from app.db.session import get_db
from app.models.user import User, UserIntegration
from app.services.audit_service import record_audit_event
from app.services.integrations_service import IntegrationsService


router = APIRouter(prefix="/integrations", tags=["Ecosystem Integrations"])


class IntegrationStatusOut(BaseModel):
    id: Optional[str] = None
    service: str
    name: str
    category: str
    description: str
    status: str  # "connected" | "disconnected" | "error"
    account_email: Optional[str] = None
    scopes: List[str] = []
    last_synced_at: Optional[str] = None
    details: str
    auth_url: Optional[str] = None


class OAuthCallbackRequest(BaseModel):
    code: str
    state: Optional[str] = None


class MockConnectRequest(BaseModel):
    service: str
    account_email: Optional[str] = "connected-user@gmail.com"


KNOWN_INTEGRATIONS = [
    {
        "service": "google",
        "name": "Google Workspace & Gmail",
        "category": "Communication & Calendar",
        "description": "Send emails, manage drafts, inspect inbox messages, and sync calendar events.",
        "details": "Requires Gmail and Google Calendar OAuth permissions.",
    },
    {
        "service": "microsoft",
        "name": "Microsoft Outlook & Calendar",
        "category": "Communication & Calendar",
        "description": "Access Outlook email messages, send replies, and manage Microsoft 365 calendar events.",
        "details": "Requires Microsoft Graph Mail.ReadWrite and Calendars.ReadWrite OAuth permissions.",
    },
    {
        "service": "ollama",
        "name": "Ollama Local LLM Endpoint",
        "category": "AI Engine",
        "description": "Run offline open-source models (Llama 3.1, Mistral, Qwen) with zero external telemetry.",
        "details": f"Configured at {getattr(settings, 'LOCAL_LLM_BASE_URL', 'http://localhost:11434/v1')}",
    },
    {
        "service": "openai_compatible",
        "name": "Cloud AI Provider (OpenAI / Groq)",
        "category": "AI Engine",
        "description": "OpenAI, Groq, DeepSeek, or vLLM endpoint for fast cloud reasoning.",
        "details": f"Configured endpoint: {getattr(settings, 'OPENAI_BASE_URL', 'https://api.openai.com/v1')}",
    },
    {
        "service": "github",
        "name": "GitHub Repositories",
        "category": "Developer Tools",
        "description": "Sync pull request deadlines, issue milestones, and sprint backlog tasks.",
        "details": "Imports developer milestones into active tasks.",
    },
    {
        "service": "notion",
        "name": "Notion Workspace",
        "category": "Knowledge Base",
        "description": "Vectorize Notion documents into pgvector RAG memory.",
        "details": "RAG chunking and semantic query pipeline.",
    },
]


async def _check_ollama_reachable() -> bool:
    base = (getattr(settings, "LOCAL_LLM_BASE_URL", "http://localhost:11434/v1") or "").rstrip("/")
    if not base:
        return False
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{base}/models")
            return resp.status_code == 200
    except Exception:
        return False


@router.get("", response_model=List[IntegrationStatusOut])
async def list_integrations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(UserIntegration).where(UserIntegration.user_id == current_user.id)
    res = await db.execute(stmt)
    records = {r.service: r for r in res.scalars().all()}

    ollama_online = await _check_ollama_reachable()

    output = []
    for ki in KNOWN_INTEGRATIONS:
        srv = ki["service"]
        rec = records.get(srv)

        if srv == "ollama":
            current_status = "connected" if ollama_online else "disconnected"
        elif srv == "openai_compatible":
            has_key = bool(
                settings.OPENAI_API_KEY
                and len(settings.OPENAI_API_KEY.strip()) > 10
                and "your-key" not in settings.OPENAI_API_KEY
            )
            current_status = "connected" if has_key else "disconnected"
        else:
            current_status = rec.status if rec else "disconnected"

        auth_link = None
        if srv == "google" and current_status != "connected" and settings.GOOGLE_CLIENT_ID:
            verifier, challenge = generate_pkce_pair()
            signed = sign_oauth_state({"uid": str(current_user.id), "srv": "google", "cv": verifier})
            auth_link = IntegrationsService.get_google_auth_url(state=signed, code_challenge=challenge)
        elif srv == "microsoft" and current_status != "connected" and settings.MICROSOFT_CLIENT_ID:
            verifier, challenge = generate_pkce_pair()
            signed = sign_oauth_state({"uid": str(current_user.id), "srv": "microsoft", "cv": verifier})
            auth_link = IntegrationsService.get_microsoft_auth_url(state=signed, code_challenge=challenge)

        output.append(
            IntegrationStatusOut(
                id=str(rec.id) if rec else None,
                service=srv,
                name=ki["name"],
                category=ki["category"],
                description=ki["description"],
                status=current_status,
                account_email=rec.account_email if rec else None,
                scopes=rec.scopes if rec else [],
                last_synced_at=rec.last_synced_at.isoformat() if rec and rec.last_synced_at else None,
                details=ki["details"],
                auth_url=auth_link,
            )
        )
    return output


@router.post("/google/auth-url")
async def get_google_auth_url(
    current_user: User = Depends(get_current_user),
):
    if not settings.GOOGLE_CLIENT_ID or not is_safe_redirect_url(settings.GOOGLE_REDIRECT_URI):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth is not configured on this server.",
        )
    verifier, challenge = generate_pkce_pair()
    signed = sign_oauth_state({"uid": str(current_user.id), "srv": "google", "cv": verifier})
    url = IntegrationsService.get_google_auth_url(state=signed, code_challenge=challenge)
    return {"auth_url": url}


@router.post("/google/callback")
async def handle_google_oauth_callback(
    payload: OAuthCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state_data = verify_oauth_state(payload.state or "")
    if not state_data or state_data.get("uid") != str(current_user.id) or state_data.get("srv") != "google":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter.",
        )

    result = await IntegrationsService.exchange_google_code(
        db=db,
        user_id=current_user.id,
        code=payload.code,
        code_verifier=state_data.get("cv"),
    )
    if not result.get("success"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.get("error", "OAuth exchange failed"),
        )
    await record_audit_event(
        db,
        action="integration.connected",
        resource_type="user_integration",
        user_id=current_user.id,
        resource_id="google",
    )
    await db.commit()
    return result


@router.post("/microsoft/auth-url")
async def get_microsoft_auth_url(
    current_user: User = Depends(get_current_user),
):
    if not settings.MICROSOFT_CLIENT_ID or not is_safe_redirect_url(settings.MICROSOFT_REDIRECT_URI):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Microsoft OAuth is not configured on this server.",
        )
    verifier, challenge = generate_pkce_pair()
    signed = sign_oauth_state({"uid": str(current_user.id), "srv": "microsoft", "cv": verifier})
    url = IntegrationsService.get_microsoft_auth_url(state=signed, code_challenge=challenge)
    return {"auth_url": url}


@router.post("/microsoft/callback")
async def handle_microsoft_oauth_callback(
    payload: OAuthCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state_data = verify_oauth_state(payload.state or "")
    if not state_data or state_data.get("uid") != str(current_user.id) or state_data.get("srv") != "microsoft":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter.",
        )

    result = await IntegrationsService.exchange_microsoft_code(
        db=db,
        user_id=current_user.id,
        code=payload.code,
        code_verifier=state_data.get("cv"),
    )
    if not result.get("success"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.get("error", "Microsoft OAuth exchange failed"),
        )
    await record_audit_event(
        db,
        action="integration.connected",
        resource_type="user_integration",
        user_id=current_user.id,
        resource_id="microsoft",
    )
    await db.commit()
    return result


@router.post("/mock-connect")
async def mock_connect(
    payload: MockConnectRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Development-only mock connection helper. Disabled unless APP_ENV=development and ALLOW_DEV_MOCKS=true."""
    if settings.is_production or not settings.ALLOW_DEV_MOCKS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Simulated integration connections are disabled in this environment.",
        )

    rec = await IntegrationsService.get_or_create_integration(db, current_user.id, payload.service)
    rec.status = "connected"
    rec.account_email = payload.account_email
    rec.access_token = f"mock-token-{uuid.uuid4().hex[:12]}"
    rec.last_synced_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(rec)
    return {"success": True, "service": rec.service, "status": rec.status, "email": rec.account_email}


@router.post("/{service}/disconnect")
async def disconnect_integration(
    service: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    success = await IntegrationsService.disconnect(db, current_user.id, service)
    await record_audit_event(
        db,
        action="integration.disconnected",
        resource_type="user_integration",
        user_id=current_user.id,
        resource_id=service,
    )
    await db.commit()
    return {"success": success, "service": service, "status": "disconnected"}


@router.post("/{service}/sync")
async def sync_integration(
    service: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(UserIntegration).where(
        UserIntegration.user_id == current_user.id,
        UserIntegration.service == service,
        UserIntegration.status == "connected",
    )
    rec = (await db.execute(stmt)).scalar_one_or_none()
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{service.capitalize()} integration is not connected.",
        )

    if service == "google":
        task_sync = await IntegrationsService.sync_google_tasks_with_db(db, current_user.id)
        cal_sync = await IntegrationsService.sync_google_calendar_to_db(db, current_user.id)
        if not task_sync.get("success") and not cal_sync.get("success"):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=cal_sync.get("error") or task_sync.get("error") or "Sync failed.",
            )

    rec.last_synced_at = datetime.now(timezone.utc)
    await db.commit()
    return {"success": True, "service": service, "last_synced_at": rec.last_synced_at.isoformat()}


@router.post("/google/extract-commitments")
async def extract_gmail_commitments(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await IntegrationsService.extract_gmail_commitments_to_inbox(db, current_user.id)


class DriveImportRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=10)
    project_id: Optional[uuid.UUID] = None
    external_file_id: Optional[str] = None


@router.post("/google/drive/import")
async def import_drive_document(
    payload: DriveImportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.ai.memory.rag_service import ingest_document
    from app.core.authorization import assert_optional_fk_owned
    from app.models.productivity import Project

    await assert_optional_fk_owned(db, Project, payload.project_id, current_user.id, "project_id")
    docs = await ingest_document(
        db=db,
        user_id=current_user.id,
        title=payload.title,
        content=payload.content,
        project_id=payload.project_id,
        metadata={"source": "google_drive", "external_file_id": payload.external_file_id},
    )
    return {"imported_chunks": len(docs), "document_ids": [str(d.id) for d in docs]}


@router.get("/google/emails")
async def get_google_emails(
    q: str = "",
    max_results: int = 5,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await IntegrationsService.search_emails(db, current_user.id, query=q, max_results=max_results)


@router.get("/google/calendar")
async def get_google_calendar(
    time_min: Optional[str] = None,
    time_max: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await IntegrationsService.list_google_calendar_events(db, current_user.id, time_min=time_min, time_max=time_max)
