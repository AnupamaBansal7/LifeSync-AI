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
    oauth_configured: bool = False
    supports_token_connect: bool = False


class OAuthCallbackRequest(BaseModel):
    code: str
    state: Optional[str] = None


class TokenConnectRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=512)


class GoogleAppPasswordRequest(BaseModel):
    email: str = Field(..., min_length=4, max_length=255)
    app_password: str = Field(..., min_length=8, max_length=128)
    calendar_ics_url: Optional[str] = Field(default=None, max_length=1000)


class OAuthConfigureRequest(BaseModel):
    client_id: str = Field(..., min_length=6, max_length=512)
    client_secret: str = Field(..., min_length=4, max_length=512)
    redirect_uri: Optional[str] = Field(default=None, max_length=512)


class AIProviderConfigureRequest(BaseModel):
    provider: str = Field(..., pattern="^(ollama_local|openai_compatible)$")
    api_key: Optional[str] = Field(default=None, max_length=512)
    base_url: Optional[str] = Field(default=None, max_length=512)
    chat_model: Optional[str] = Field(default=None, max_length=128)


def _persist_env_updates(updates: Dict[str, str]) -> None:
    """Safely update non-production .env keys in place so config survives restarts."""
    from pathlib import Path

    env_path = Path(".env")
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            k = line.split("=", 1)[0].strip()
            if k in remaining:
                val = remaining.pop(k).replace('"', "")
                new_lines.append(f'{k}="{val}"')
                continue
        new_lines.append(line)
    for k, v in remaining.items():
        val = v.replace('"', "")
        new_lines.append(f'{k}="{val}"')
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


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
        "description": "Sync assigned issues, bugs, and milestones directly into your active Task backlog.",
        "details": "Connect via GitHub OAuth or a verified Personal Access Token (repo + read:user).",
    },
    {
        "service": "notion",
        "name": "Notion Workspace",
        "category": "Knowledge Base",
        "description": "Sync shared Notion workspace pages directly into your PostgreSQL RAG Knowledge Base.",
        "details": "Connect via Notion OAuth or an Internal Integration Secret.",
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
        oauth_configured = False
        supports_token_connect = srv in {"github", "notion"}
        if srv == "google" and settings.GOOGLE_CLIENT_ID:
            oauth_configured = bool(settings.GOOGLE_CLIENT_SECRET)
            if current_status != "connected":
                verifier, challenge = generate_pkce_pair()
                signed = sign_oauth_state({"uid": str(current_user.id), "srv": "google", "cv": verifier})
                auth_link = IntegrationsService.get_google_auth_url(state=signed, code_challenge=challenge)
        elif srv == "microsoft" and settings.MICROSOFT_CLIENT_ID:
            oauth_configured = bool(settings.MICROSOFT_CLIENT_SECRET)
            if current_status != "connected":
                verifier, challenge = generate_pkce_pair()
                signed = sign_oauth_state({"uid": str(current_user.id), "srv": "microsoft", "cv": verifier})
                auth_link = IntegrationsService.get_microsoft_auth_url(state=signed, code_challenge=challenge)
        elif srv == "github" and getattr(settings, "GITHUB_CLIENT_ID", ""):
            oauth_configured = bool(getattr(settings, "GITHUB_CLIENT_SECRET", ""))
            if current_status != "connected":
                signed = sign_oauth_state({"uid": str(current_user.id), "srv": "github"})
                auth_link = IntegrationsService.get_github_auth_url(state=signed)
        elif srv == "notion" and getattr(settings, "NOTION_CLIENT_ID", ""):
            oauth_configured = bool(getattr(settings, "NOTION_CLIENT_SECRET", ""))
            if current_status != "connected":
                signed = sign_oauth_state({"uid": str(current_user.id), "srv": "notion"})
                auth_link = IntegrationsService.get_notion_auth_url(state=signed)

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
                oauth_configured=oauth_configured,
                supports_token_connect=supports_token_connect,
            )
        )
    return output


@router.post("/google/connect-app-password")
async def connect_google_with_app_password(
    payload: GoogleAppPasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Connect real Gmail (IMAP + SMTP) and optional Google Calendar (.ics URL) using a Google App Password."""
    result = await IntegrationsService.connect_google_app_password(
        db=db,
        user_id=current_user.id,
        email_addr=payload.email,
        app_password=payload.app_password,
        calendar_ics_url=payload.calendar_ics_url,
    )
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "Gmail connection failed"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="google")
    await db.commit()
    return result


@router.post("/{service}/configure-oauth")
async def configure_oauth_credentials(
    service: str,
    payload: OAuthConfigureRequest,
    current_user: User = Depends(get_current_user),
):
    """Save OAuth Client ID/Secret in non-production dev environments and immediately return consent auth_url."""
    if settings.is_production:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Runtime OAuth credential updates via UI are disabled in production.",
        )
    srv = service.lower()
    if srv not in {"google", "microsoft"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported OAuth provider.")

    clean_id = payload.client_id.strip()
    clean_secret = payload.client_secret.strip()
    redirect_uri = (payload.redirect_uri or getattr(settings, f"{srv.upper()}_REDIRECT_URI")).strip()
    if not is_safe_redirect_url(redirect_uri):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe redirect URI.")

    if srv == "google":
        settings.GOOGLE_CLIENT_ID = clean_id
        settings.GOOGLE_CLIENT_SECRET = clean_secret
        settings.GOOGLE_REDIRECT_URI = redirect_uri
        _persist_env_updates({
            "GOOGLE_CLIENT_ID": clean_id,
            "GOOGLE_CLIENT_SECRET": clean_secret,
            "GOOGLE_REDIRECT_URI": redirect_uri,
        })
        verifier, challenge = generate_pkce_pair()
        signed = sign_oauth_state({"uid": str(current_user.id), "srv": "google", "cv": verifier})
        url = IntegrationsService.get_google_auth_url(state=signed, code_challenge=challenge)
        return {"success": True, "service": "google", "auth_url": url}

    settings.MICROSOFT_CLIENT_ID = clean_id
    settings.MICROSOFT_CLIENT_SECRET = clean_secret
    settings.MICROSOFT_REDIRECT_URI = redirect_uri
    _persist_env_updates({
        "MICROSOFT_CLIENT_ID": clean_id,
        "MICROSOFT_CLIENT_SECRET": clean_secret,
        "MICROSOFT_REDIRECT_URI": redirect_uri,
    })
    verifier, challenge = generate_pkce_pair()
    signed = sign_oauth_state({"uid": str(current_user.id), "srv": "microsoft", "cv": verifier})
    url = IntegrationsService.get_microsoft_auth_url(state=signed, code_challenge=challenge)
    return {"success": True, "service": "microsoft", "auth_url": url}


@router.post("/ai-provider/configure")
async def configure_ai_provider(
    payload: AIProviderConfigureRequest,
    current_user: User = Depends(get_current_user),
):
    """Switch or configure Cloud AI (Groq/Gemini/OpenRouter/OpenAI) or Local Ollama without manual restart."""
    if settings.is_production:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Runtime AI provider configuration via UI is disabled in production.",
        )
    from app.ai.providers import ProviderRegistry

    updates: Dict[str, str] = {"DEFAULT_AI_PROVIDER": payload.provider}
    settings.DEFAULT_AI_PROVIDER = payload.provider

    if payload.provider == "ollama_local":
        if payload.base_url:
            settings.LOCAL_LLM_BASE_URL = payload.base_url.strip()
            updates["LOCAL_LLM_BASE_URL"] = settings.LOCAL_LLM_BASE_URL
        if payload.chat_model:
            settings.LOCAL_CHAT_MODEL = payload.chat_model.strip()
            updates["LOCAL_CHAT_MODEL"] = settings.LOCAL_CHAT_MODEL
        _persist_env_updates(updates)
        ProviderRegistry.reset_cache()
        provider = ProviderRegistry.get_provider("ollama_local")
        reply = await provider.chat_complete(
            messages=[{"role": "user", "content": "Reply with 'OK' only."}],
            max_tokens=16,
        )
        if not reply:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Ollama did not respond at {settings.LOCAL_LLM_BASE_URL}.")
        return {"success": True, "provider": "ollama_local", "model": await provider.resolve_chat_model()}

    if not payload.api_key or len(payload.api_key.strip()) < 10:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A valid API key is required for cloud AI provider.")
    settings.OPENAI_API_KEY = payload.api_key.strip()
    updates["OPENAI_API_KEY"] = settings.OPENAI_API_KEY
    if payload.base_url:
        settings.OPENAI_BASE_URL = payload.base_url.strip()
        updates["OPENAI_BASE_URL"] = settings.OPENAI_BASE_URL
    if payload.chat_model:
        settings.DEFAULT_CHAT_MODEL = payload.chat_model.strip()
        updates["DEFAULT_CHAT_MODEL"] = settings.DEFAULT_CHAT_MODEL
    _persist_env_updates(updates)
    ProviderRegistry.reset_cache()
    provider = ProviderRegistry.get_provider("openai_compatible")
    test_reply = await provider.chat_complete(
        messages=[{"role": "user", "content": "Reply with 'OK' only."}],
        max_tokens=16,
    )
    if not test_reply:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="API endpoint or key did not return a valid chat response.")
    return {"success": True, "provider": "openai_compatible", "model": settings.DEFAULT_CHAT_MODEL}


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


@router.post("/github/auth-url")
async def get_github_auth_url(
    current_user: User = Depends(get_current_user),
):
    if not getattr(settings, "GITHUB_CLIENT_ID", "") or not is_safe_redirect_url(getattr(settings, "GITHUB_REDIRECT_URI", "")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GitHub OAuth is not configured on this server. You can connect using a Personal Access Token instead.",
        )
    signed = sign_oauth_state({"uid": str(current_user.id), "srv": "github"})
    return {"auth_url": IntegrationsService.get_github_auth_url(state=signed)}


@router.post("/github/callback")
async def handle_github_oauth_callback(
    payload: OAuthCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state_data = verify_oauth_state(payload.state or "")
    if not state_data or state_data.get("uid") != str(current_user.id) or state_data.get("srv") != "github":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state parameter.")
    result = await IntegrationsService.exchange_github_code(db=db, user_id=current_user.id, code=payload.code)
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "GitHub OAuth failed"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="github")
    await db.commit()
    return result


@router.post("/github/connect-token")
async def connect_github_with_token(
    payload: TokenConnectRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await IntegrationsService.connect_github_with_token(db=db, user_id=current_user.id, token=payload.token)
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "Invalid GitHub token"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="github")
    await db.commit()
    return result


class GitHubUsernameRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)


@router.post("/github/connect-username")
async def connect_github_with_username(
    payload: GitHubUsernameRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Connect a GitHub account via public handle for open issue & PR tracking (no token required)."""
    result = await IntegrationsService.connect_github_public_username(db=db, user_id=current_user.id, username=payload.username)
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "GitHub username lookup failed"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="github")
    await db.commit()
    return result


@router.post("/notion/auth-url")
async def get_notion_auth_url(
    current_user: User = Depends(get_current_user),
):
    if not getattr(settings, "NOTION_CLIENT_ID", "") or not is_safe_redirect_url(getattr(settings, "NOTION_REDIRECT_URI", "")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notion OAuth is not configured on this server. You can connect using an Internal Integration Secret instead.",
        )
    signed = sign_oauth_state({"uid": str(current_user.id), "srv": "notion"})
    return {"auth_url": IntegrationsService.get_notion_auth_url(state=signed)}


@router.post("/notion/callback")
async def handle_notion_oauth_callback(
    payload: OAuthCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state_data = verify_oauth_state(payload.state or "")
    if not state_data or state_data.get("uid") != str(current_user.id) or state_data.get("srv") != "notion":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state parameter.")
    result = await IntegrationsService.exchange_notion_code(db=db, user_id=current_user.id, code=payload.code)
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "Notion OAuth failed"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="notion")
    await db.commit()
    return result


@router.post("/notion/connect-token")
async def connect_notion_with_token(
    payload: TokenConnectRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await IntegrationsService.connect_notion_with_token(db=db, user_id=current_user.id, token=payload.token)
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.get("error", "Invalid Notion token"))
    await record_audit_event(db, action="integration.connected", resource_type="user_integration", user_id=current_user.id, resource_id="notion")
    await db.commit()
    return result


@router.post("/{service}/verify")
async def verify_integration(
    service: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if service == "ollama":
        reachable = await _check_ollama_reachable()
        if not reachable:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Ollama is unreachable at {settings.LOCAL_LLM_BASE_URL}.")
        return {"success": True, "connected": True, "service": "ollama", "endpoint": settings.LOCAL_LLM_BASE_URL}
    if service == "openai_compatible":
        has_key = bool(settings.OPENAI_API_KEY and len(settings.OPENAI_API_KEY.strip()) > 10 and "your-key" not in settings.OPENAI_API_KEY)
        if not has_key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="OPENAI_API_KEY is not configured in .env.")
        return {"success": True, "connected": True, "service": "openai_compatible", "endpoint": settings.OPENAI_BASE_URL}
    res = await IntegrationsService.verify_connection(db, current_user.id, service)
    if not res.get("connected"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error", f"{service} verification failed"))
    return res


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

    sync_detail = f"Synced {service} successfully."
    sync_summary: Dict[str, Any] = {}
    if service == "google":
        task_sync = await IntegrationsService.sync_google_tasks_with_db(db, current_user.id)
        cal_sync = await IntegrationsService.sync_google_calendar_to_db(db, current_user.id)
        if not task_sync.get("success") and not cal_sync.get("success"):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=cal_sync.get("error") or task_sync.get("error") or "Sync failed.",
            )
        sync_summary = {"tasks": task_sync, "calendar": cal_sync}
        sync_detail = f"Synced {cal_sync.get('synced', 0)} Google Calendar event(s) and {task_sync.get('synced_count', 0)} task(s)."
    elif service == "microsoft":
        cal_sync = await IntegrationsService.sync_microsoft_calendar_to_db(db, current_user.id)
        if not cal_sync.get("success"):
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=cal_sync.get("error") or "Microsoft Calendar sync failed.")
        sync_summary = {"calendar": cal_sync}
        sync_detail = f"Synced {cal_sync.get('synced', 0)} Outlook Calendar event(s)."
    elif service == "github":
        gh_sync = await IntegrationsService.sync_github_issues_to_db(db, current_user.id)
        if not gh_sync.get("success"):
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=gh_sync.get("error") or "GitHub sync failed.")
        sync_summary = gh_sync
        sync_detail = f"Synced {gh_sync.get('inserted', 0)} new and {gh_sync.get('updated', 0)} updated GitHub issue(s) into Tasks."
    elif service == "notion":
        notion_sync = await IntegrationsService.sync_notion_pages_to_db(db, current_user.id)
        if not notion_sync.get("success"):
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=notion_sync.get("error") or "Notion sync failed.")
        sync_summary = notion_sync
        sync_detail = f"Synced {notion_sync.get('pages_synced', 0)} Notion page(s) ({notion_sync.get('chunks_ingested', 0)} knowledge chunks)."

    rec.last_synced_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "success": True,
        "service": service,
        "detail": sync_detail,
        "summary": sync_summary,
        "last_synced_at": rec.last_synced_at.isoformat(),
    }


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
