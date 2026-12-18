import asyncio
import base64
from datetime import datetime, timedelta, timezone
from email import policy as email_policy
from email.header import decode_header
from email.message import EmailMessage
from email.parser import BytesParser
import imaplib
import ipaddress
import json
import logging
import smtplib
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import uuid
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models.productivity import Task
from app.models.user import UserIntegration


logger = logging.getLogger(__name__)


def _is_allowed_dev_mock(token: Optional[str], prefix: str = "mock-") -> bool:
    """Only permit simulated integration tokens in non-production with ALLOW_DEV_MOCKS=True."""
    return bool(
        token
        and token.startswith(prefix)
        and not settings.is_production
        and settings.ALLOW_DEV_MOCKS
    )


def _parse_app_password_cred(raw_token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_token or not raw_token.startswith("{"):
        return None
    try:
        parsed = json.loads(raw_token)
        if isinstance(parsed, dict) and parsed.get("mode") == "app_password" and parsed.get("email") and parsed.get("app_password"):
            return parsed
    except Exception:
        return None
    return None


def _is_safe_https_feed_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
        if parsed.scheme != "https" or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        except ValueError:
            # Resolve DNS to guard against private/loopback SSRF
            try:
                resolved = socket.gethostbyname(host)
                ip_res = ipaddress.ip_address(resolved)
                if ip_res.is_private or ip_res.is_loopback or ip_res.is_link_local:
                    return False
            except Exception:
                return False
        return True
    except Exception:
        return False


def _decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    parts = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _verify_gmail_imap_sync(email_addr: str, app_password: str) -> Tuple[bool, Optional[str]]:
    try:
        conn = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=12)
        conn.login(email_addr, app_password)
        conn.logout()
        return True, None
    except imaplib.IMAP4.error as exc:
        msg = str(exc)
        if "application-specific password required" in msg.lower() or "invalid credentials" in msg.lower():
            return (
                False,
                "Google rejected your password. Google blocks regular Gmail passwords for IMAP/SMTP — generate a 16-character App Password at myaccount.google.com/apppasswords (requires 2-Step Verification).",
            )
        return False, f"Gmail IMAP login failed: {msg}"
    except Exception as exc:
        return False, f"Could not connect to Gmail IMAP: {exc}"


def _send_gmail_smtp_sync(email_addr: str, app_password: str, recipient: str, subject: str, body: str) -> Dict[str, Any]:
    try:
        msg = EmailMessage()
        msg.set_content(body)
        msg["From"] = email_addr
        msg["To"] = recipient
        msg["Subject"] = subject
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(email_addr, app_password)
            smtp.send_message(msg)
        return {
            "success": True,
            "message_id": f"smtp-{uuid.uuid4().hex[:10]}",
            "recipient": recipient,
            "subject": subject,
            "status": "sent",
        }
    except Exception as exc:
        return {"success": False, "error": f"Gmail SMTP send failed: {exc}"}


def _fetch_gmail_imap_sync(
    email_addr: str,
    app_password: str,
    folder: str = "inbox",
    query: str = "",
    limit: int = 15,
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    mailbox_map = {
        "inbox": "INBOX",
        "unread": "INBOX",
        "important": "INBOX",
        "sent": '"[Gmail]/Sent Mail"',
        "drafts": '"[Gmail]/Drafts"',
    }
    f_low = (folder or "inbox").lower()
    mailbox = mailbox_map.get(f_low, "INBOX")
    try:
        conn = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=15)
        conn.login(email_addr, app_password)
        status_sel, _ = conn.select(mailbox, readonly=True)
        if status_sel != "OK":
            conn.select("INBOX", readonly=True)

        search_criteria = "UNSEEN" if f_low == "unread" else ("FLAGGED" if f_low == "important" else "ALL")
        typ, data = conn.search(None, search_criteria)
        if typ != "OK" or not data or not data[0]:
            conn.logout()
            return [], None

        ids = data[0].split()
        recent_ids = list(reversed(ids))[: min(max(limit * 2, 15), 40)]
        messages: List[Dict[str, Any]] = []
        q_low = (query or "").strip().lower()

        for raw_id in recent_ids:
            t_f, msg_data = conn.fetch(raw_id, "(FLAGS BODY.PEEK[])")
            if t_f != "OK" or not msg_data:
                continue
            raw_bytes = None
            flags_str = ""
            for item in msg_data:
                if isinstance(item, tuple):
                    flags_str = str(item[0])
                    raw_bytes = item[1]
            if not raw_bytes:
                continue
            parsed = BytesParser(policy=email_policy.default).parsebytes(raw_bytes)
            subj = _decode_mime_header(parsed.get("Subject")) or "(No Subject)"
            sender = _decode_mime_header(parsed.get("From")) or "unknown"
            to_addr = _decode_mime_header(parsed.get("To")) or email_addr
            date_str = str(parsed.get("Date") or datetime.now(timezone.utc).isoformat())

            body_text = ""
            if parsed.is_multipart():
                for part in parsed.walk():
                    if part.get_content_type() == "text/plain" and not part.get_content_disposition():
                        try:
                            body_text = part.get_content()
                            break
                        except Exception:
                            pass
            else:
                try:
                    body_text = parsed.get_content()
                except Exception:
                    body_text = ""
            body_text = str(body_text or "").strip()

            if q_low and q_low not in subj.lower() and q_low not in sender.lower() and q_low not in body_text.lower():
                continue

            is_read = "\\Seen" in flags_str
            is_starred = "\\Flagged" in flags_str
            messages.append({
                "id": f"imap-{raw_id.decode('ascii', errors='ignore')}",
                "thread_id": f"imap-{raw_id.decode('ascii', errors='ignore')}",
                "sender": sender,
                "sender_name": sender.split("<")[0].strip().strip('"'),
                "recipient": to_addr,
                "subject": subj,
                "snippet": body_text[:220],
                "body": body_text[:4000],
                "date": date_str,
                "is_read": is_read,
                "is_starred": is_starred,
                "folder": f_low,
                "labels": (["UNREAD"] if not is_read else []) + (["IMPORTANT"] if is_starred else []),
                "has_attachments": False,
                "attachments": [],
                "source_provider": "google",
            })
            if len(messages) >= limit:
                break

        conn.logout()
        return messages, None
    except Exception as exc:
        return None, f"Gmail IMAP sync error: {exc}"


def _parse_ics_events(ics_text: str) -> List[Dict[str, Any]]:
    """Minimal RFC5545 VEVENT parser for Google/Apple/Outlook private .ics calendar URLs."""
    # Unfold RFC5545 wrapped lines
    unfolded = ics_text.replace("\r\n ", "").replace("\r\n\t", "").replace("\n ", "").replace("\n\t", "")
    events: List[Dict[str, Any]] = []
    current: Optional[Dict[str, str]] = None
    for raw_line in unfolded.splitlines():
        line = raw_line.strip()
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            uid = current.get("UID") or f"ics-{uuid.uuid4().hex[:8]}"
            summary = current.get("SUMMARY") or "Calendar Event"
            dt_start = current.get("DTSTART")
            dt_end = current.get("DTEND") or dt_start
            if dt_start:
                events.append({
                    "id": uid,
                    "title": summary,
                    "start": _parse_ics_dt(dt_start),
                    "end": _parse_ics_dt(dt_end) if dt_end else _parse_ics_dt(dt_start),
                })
            current = None
        elif current is not None and ":" in line:
            key_part, val_part = line.split(":", 1)
            key = key_part.split(";", 1)[0].upper()
            current[key] = val_part.replace("\\n", "\n").replace("\\,", ",")
    return [e for e in events if e.get("start")]


def _parse_ics_dt(raw: str) -> Optional[str]:
    clean = raw.strip()
    try:
        if len(clean) == 8 and clean.isdigit():
            dt = datetime.strptime(clean, "%Y%m%d").replace(tzinfo=timezone.utc)
            return dt.isoformat()
        if clean.endswith("Z"):
            dt = datetime.strptime(clean, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return dt.isoformat()
        if "T" in clean and len(clean) >= 15:
            dt = datetime.strptime(clean[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
            return dt.isoformat()
        return datetime.fromisoformat(clean.replace("Z", "+00:00")).isoformat()
    except Exception:
        return None


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"

# Gmail Endpoints
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GMAIL_DRAFT_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
GMAIL_MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
GMAIL_THREADS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/threads"

# Google Calendar Endpoints
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
CALENDAR_FREEBUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"

# Google Drive & Docs Endpoints
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DOCS_BASE_URL = "https://docs.googleapis.com/v1/documents"
SHEETS_BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets"
TASKS_BASE_URL = "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks"

DEFAULT_GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/userinfo.email",
]

# Microsoft Outlook & Graph Endpoints
MICROSOFT_AUTH_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
MICROSOFT_TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
MICROSOFT_GRAPH_BASE = "https://graph.microsoft.com/v1.0"
MICROSOFT_MESSAGES_URL = "https://graph.microsoft.com/v1.0/me/messages"
MICROSOFT_SEND_URL = "https://graph.microsoft.com/v1.0/me/sendMail"
DEFAULT_MICROSOFT_SCOPES = [
    "offline_access",
    "User.Read",
    "Mail.ReadWrite",
    "Mail.Send",
    "Calendars.ReadWrite",
]
MICROSOFT_EVENTS_URL = "https://graph.microsoft.com/v1.0/me/events"

# GitHub Endpoints
GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_BASE = "https://api.github.com"
DEFAULT_GITHUB_SCOPES = ["read:user", "user:email", "repo"]

# Notion Endpoints
NOTION_AUTH_URL = "https://api.notion.com/v1/oauth/authorize"
NOTION_TOKEN_URL = "https://api.notion.com/v1/oauth/token"
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
DEFAULT_NOTION_SCOPES = ["read_content"]


class IntegrationsService:
    @staticmethod
    def get_google_auth_url(state: str, code_challenge: Optional[str] = None) -> str:
        client_id = settings.GOOGLE_CLIENT_ID
        redirect_uri = settings.GOOGLE_REDIRECT_URI
        scope_str = "%20".join(DEFAULT_GOOGLE_SCOPES)
        url = (
            f"{GOOGLE_AUTH_URL}?client_id={client_id}"
            f"&redirect_uri={redirect_uri}"
            f"&response_type=code"
            f"&scope={scope_str}"
            f"&access_type=offline"
            f"&prompt=consent"
            f"&state={state}"
        )
        if code_challenge:
            url += f"&code_challenge={code_challenge}&code_challenge_method=S256"
        return url

    @staticmethod
    async def get_or_create_integration(
        db: AsyncSession,
        user_id: uuid.UUID,
        service: str,
    ) -> UserIntegration:
        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.service == service,
        )
        res = await db.execute(stmt)
        record = res.scalar_one_or_none()
        if not record:
            record = UserIntegration(
                user_id=user_id,
                service=service,
                status="disconnected",
                scopes=[],
                config_data={},
            )
            db.add(record)
            await db.flush()
        return record

    @staticmethod
    async def exchange_google_code(
        db: AsyncSession,
        user_id: uuid.UUID,
        code: str,
        code_verifier: Optional[str] = None,
    ) -> Dict[str, Any]:
        integration = await IntegrationsService.get_or_create_integration(db, user_id, "google")

        if not settings.GOOGLE_CLIENT_SECRET or not settings.GOOGLE_CLIENT_ID:
            if not settings.is_production and settings.ALLOW_DEV_MOCKS:
                integration.status = "connected"
                integration.account_email = "connected-user@gmail.com"
                integration.access_token = encrypt_secret(f"mock-token-{code[:12]}")
                integration.refresh_token = encrypt_secret("mock-refresh-token")
                integration.scopes = DEFAULT_GOOGLE_SCOPES
                integration.token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
                integration.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "service": "google",
                    "email": integration.account_email,
                    "message": "Connected in explicit dev-mock mode.",
                }
            return {"success": False, "error": "Google OAuth client credentials are not configured."}

        token_payload = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        }
        if code_verifier:
            token_payload["code_verifier"] = code_verifier

        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(GOOGLE_TOKEN_URL, data=token_payload)
            if token_resp.status_code != 200:
                integration.status = "error"
                await db.commit()
                return {"success": False, "error": f"OAuth token exchange failed: {token_resp.text}"}

            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")
            expires_in = token_data.get("expires_in", 3600)

            userinfo_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            user_email = userinfo_resp.json().get("email") if userinfo_resp.status_code == 200 else None

            integration.status = "connected"
            integration.account_email = user_email or "google-user@gmail.com"
            integration.access_token = encrypt_secret(access_token)
            if refresh_token:
                integration.refresh_token = encrypt_secret(refresh_token)
            integration.token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            integration.scopes = DEFAULT_GOOGLE_SCOPES
            integration.last_synced_at = datetime.now(timezone.utc)
            await db.commit()

            return {
                "success": True,
                "service": "google",
                "email": integration.account_email,
                "message": "Google Workspace connected successfully.",
            }

    @staticmethod
    async def disconnect(
        db: AsyncSession,
        user_id: uuid.UUID,
        service: str,
    ) -> bool:
        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.service == service,
        )
        res = await db.execute(stmt)
        record = res.scalar_one_or_none()
        if record:
            record.status = "disconnected"
            record.access_token = None
            record.refresh_token = None
            record.account_email = None
            record.token_expires_at = None
            await db.commit()
            return True
        return False

    @staticmethod
    async def get_valid_google_token(
        db: Optional[AsyncSession],
        user_id: uuid.UUID,
    ) -> Optional[str]:
        if db is None:
            return None

        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.service == "google",
            UserIntegration.status == "connected",
        )
        res = await db.execute(stmt)
        record = res.scalar_one_or_none()
        if not record or not record.access_token:
            return None

        decrypted_access = decrypt_secret(record.access_token)
        decrypted_refresh = decrypt_secret(record.refresh_token)
        if not decrypted_access:
            return None
        if decrypted_access.startswith("mock-token") and (settings.is_production or not settings.ALLOW_DEV_MOCKS):
            return None

        # Check if refresh is needed
        if record.token_expires_at and record.token_expires_at < datetime.now(timezone.utc) and decrypted_refresh:
            if settings.GOOGLE_CLIENT_SECRET and not decrypted_access.startswith("mock-token"):
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        resp = await client.post(
                            GOOGLE_TOKEN_URL,
                            data={
                                "client_id": settings.GOOGLE_CLIENT_ID,
                                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                                "refresh_token": decrypted_refresh,
                                "grant_type": "refresh_token",
                            },
                        )
                        if resp.status_code == 200:
                            data = resp.json()
                            decrypted_access = data["access_token"]
                            record.access_token = encrypt_secret(decrypted_access)
                            record.token_expires_at = datetime.now(timezone.utc) + timedelta(
                                seconds=data.get("expires_in", 3600)
                            )
                            await db.commit()
                        else:
                            record.status = "error"
                            await db.commit()
                            return None
                except Exception:
                    return None

        return decrypted_access

    @staticmethod
    async def connect_google_app_password(
        db: AsyncSession,
        user_id: uuid.UUID,
        email_addr: str,
        app_password: str,
        calendar_ics_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verify live Gmail App Password against imap.gmail.com and optional HTTPS .ics Calendar URL."""
        clean_email = (email_addr or "").strip()
        clean_pwd = (app_password or "").replace(" ", "").strip()
        if "@" not in clean_email or len(clean_pwd) < 8:
            return {"success": False, "error": "Enter a valid Gmail address and 16-character Google App Password."}

        clean_ics = (calendar_ics_url or "").strip() or None
        if clean_ics and not _is_safe_https_feed_url(clean_ics):
            return {"success": False, "error": "Calendar iCal URL must be a public HTTPS feed URL."}

        ok, err_msg = await asyncio.to_thread(_verify_gmail_imap_sync, clean_email, clean_pwd)
        if not ok:
            return {"success": False, "error": err_msg or "Gmail IMAP verification failed."}

        payload = {
            "mode": "app_password",
            "email": clean_email,
            "app_password": clean_pwd,
            **({"calendar_ics_url": clean_ics} if clean_ics else {}),
        }
        scopes = ["gmail.imap", "gmail.smtp"] + (["calendar.ics"] if clean_ics else [])

        integration = await IntegrationsService.get_or_create_integration(db, user_id, "google")
        integration.status = "connected"
        integration.account_email = clean_email
        integration.access_token = encrypt_secret(json.dumps(payload))
        integration.refresh_token = None
        integration.token_expires_at = None
        integration.scopes = scopes
        integration.last_synced_at = datetime.now(timezone.utc)
        await db.commit()
        return {
            "success": True,
            "service": "google",
            "mode": "app_password",
            "email": clean_email,
            "scopes": scopes,
        }

    # =========================================================================
    # GMAIL CAPABILITIES
    # =========================================================================

    @staticmethod
    async def send_email(
        db: AsyncSession,
        user_id: uuid.UUID,
        recipient: str,
        subject: str,
        body: str,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {
                "success": False,
                "error": "Gmail is not connected. Connect Google Workspace in Integrations first.",
            }

        app_cred = _parse_app_password_cred(token)
        if app_cred:
            return await asyncio.to_thread(
                _send_gmail_smtp_sync,
                app_cred["email"],
                app_cred["app_password"],
                recipient,
                subject,
                body,
            )

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {
                "success": True,
                "message_id": f"msg-{uuid.uuid4().hex[:10]}",
                "recipient": recipient,
                "subject": subject,
                "status": "delivered_in_simulation",
                "note": "Delivered successfully in simulated integration mode.",
            }

        msg = EmailMessage()
        msg.set_content(body)
        msg["To"] = recipient
        msg["Subject"] = subject
        raw_msg = base64.urlsafe_b64encode(msg.as_bytes()).decode()

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    GMAIL_SEND_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"raw": raw_msg},
                )
                if resp.status_code in (200, 201):
                    data = resp.json()
                    return {
                        "success": True,
                        "message_id": data.get("id"),
                        "recipient": recipient,
                        "subject": subject,
                        "status": "sent",
                    }
                return {"success": False, "error": f"Gmail API error ({resp.status_code}): {resp.text}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to send email: {str(e)}"}

    @staticmethod
    async def create_draft(
        db: AsyncSession,
        user_id: uuid.UUID,
        recipient: str,
        subject: str,
        body: str,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {
                "success": False,
                "error": "Gmail is not connected. Connect Google Workspace in Integrations to save drafts.",
            }

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {
                "success": True,
                "draft_id": f"draft-{uuid.uuid4().hex[:8]}",
                "recipient": recipient,
                "subject": subject,
                "body": body,
                "status": "drafted_in_simulation",
            }

        msg = EmailMessage()
        msg.set_content(body)
        msg["To"] = recipient
        msg["Subject"] = subject
        raw_msg = base64.urlsafe_b64encode(msg.as_bytes()).decode()

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    GMAIL_DRAFT_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"message": {"raw": raw_msg}},
                )
                if resp.status_code in (200, 201):
                    return {"success": True, "draft_id": resp.json().get("id"), "recipient": recipient, "subject": subject}
                return {"success": False, "error": f"Gmail Draft error: {resp.text}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @staticmethod
    async def search_emails(
        db: AsyncSession,
        user_id: uuid.UUID,
        query: str = "",
        max_results: int = 5,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Gmail is not connected. Please connect Google Workspace in Integrations."}

        app_cred = _parse_app_password_cred(token)
        if app_cred:
            msgs, err = await asyncio.to_thread(
                _fetch_gmail_imap_sync,
                app_cred["email"],
                app_cred["app_password"],
                "inbox",
                query,
                max_results,
            )
            if err:
                return {"success": False, "error": err}
            return {
                "success": True,
                "status": "success",
                "count": len(msgs or []),
                "emails": msgs or [],
                "messages": msgs or [],
            }

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            mock_emails = [
                {
                    "id": "msg-001",
                    "thread_id": "th-001",
                    "sender": "placement.office@university.edu",
                    "subject": "Campus Placement Drive: Google & Microsoft Registration Deadline",
                    "snippet": "All final year CS/IT students must register for the upcoming placement round by Friday 5 PM...",
                    "date": "2026-11-20T10:30:00Z",
                    "labels": ["INBOX", "IMPORTANT"],
                },
                {
                    "id": "msg-002",
                    "thread_id": "th-002",
                    "sender": "prof.sharma@university.edu",
                    "subject": "DBMS Capstone Project Review Schedule",
                    "snippet": "Please submit your interim report and architecture diagrams before the project lab tomorrow...",
                    "date": "2026-11-19T14:15:00Z",
                    "labels": ["INBOX"],
                },
                {
                    "id": "msg-003",
                    "thread_id": "th-003",
                    "sender": "rahul.gupta@startup.io",
                    "subject": "Project Meeting & API Integration Sync",
                    "snippet": "Hey, let's catch up tomorrow regarding our project milestones and next steps...",
                    "date": "2026-11-20T08:00:00Z",
                    "labels": ["INBOX"],
                },
            ]
            q_low = query.lower()
            filtered = [m for m in mock_emails if not q_low or q_low in m["subject"].lower() or q_low in m["sender"].lower() or q_low in m["snippet"].lower()]
            return {
                "success": True,
                "status": "success",
                "count": len(filtered),
                "emails": filtered[:max_results],
                "messages": filtered[:max_results],
            }


        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                params = {"maxResults": max_results}
                if query:
                    params["q"] = query
                resp = await client.get(
                    GMAIL_MESSAGES_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    msg_refs = data.get("messages", [])
                    detailed = []
                    for m in msg_refs[:max_results]:
                        m_resp = await client.get(
                            f"{GMAIL_MESSAGES_URL}/{m['id']}",
                            headers={"Authorization": f"Bearer {token}"},
                            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
                        )
                        if m_resp.status_code == 200:
                            m_data = m_resp.json()
                            headers_map = {h["name"]: h["value"] for h in m_data.get("payload", {}).get("headers", [])}
                            detailed.append({
                                "id": m["id"],
                                "thread_id": m.get("threadId"),
                                "sender": headers_map.get("From", ""),
                                "subject": headers_map.get("Subject", "No Subject"),
                                "snippet": m_data.get("snippet", ""),
                                "date": headers_map.get("Date", ""),
                                "labels": m_data.get("labelIds", []),
                            })
                    return {"success": True, "count": len(detailed), "messages": detailed}
                return {"success": False, "error": f"Gmail search error ({resp.status_code}): {resp.text}"}
        except Exception as e:
            return {"success": False, "error": f"Failed to search Gmail: {str(e)}"}

    @staticmethod
    async def read_email_thread(
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: str,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Gmail is not connected."}

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {
                "success": True,
                "status": "success",
                "id": message_id,
                "messages": [{"id": message_id, "snippet": "Campus Placement Drive"}],
                "sender": "placement.office@university.edu",
                "subject": "Campus Placement Drive: Google & Microsoft Registration Deadline",
                "date": "2026-11-20T10:30:00Z",
                "body": (

                    "Dear Candidates,\n\n"
                    "The registration deadline for the upcoming Google & Microsoft Campus Drive is this Friday at 5:00 PM. "
                    "Ensure you have submitted: 1) Your updated resume in PDF format, 2) GitHub repository links, and 3) Academic transcripts. "
                    "Late submissions will strictly not be entertained.\n\n"
                    "Regards,\nPlacement Cell"
                ),
                "summary": "Mandatory campus drive registration deadline is Friday 5:00 PM. Requires resume PDF, GitHub link, and transcripts.",
                "action_items": [
                    "Submit updated resume in PDF format before Friday 5 PM",
                    "Attach GitHub repository link",
                    "Upload academic transcripts",
                ],
            }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{GMAIL_MESSAGES_URL}/{message_id}",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    headers_map = {h["name"]: h["value"] for h in data.get("payload", {}).get("headers", [])}
                    body = data.get("snippet", "")
                    return {
                        "success": True,
                        "id": message_id,
                        "sender": headers_map.get("From", ""),
                        "subject": headers_map.get("Subject", "No Subject"),
                        "date": headers_map.get("Date", ""),
                        "body": body,
                        "summary": body[:300],
                        "action_items": ["Review message contents and follow up as necessary."],
                    }
                return {"success": False, "error": f"Failed to read email: {resp.text}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @staticmethod
    async def reply_email(
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: str,
        body: str,
    ) -> Dict[str, Any]:
        email_data = await IntegrationsService.read_email_thread(db, user_id, message_id)
        if not email_data.get("success"):
            return email_data
        sender = email_data.get("sender", "")
        subject = email_data.get("subject", "")
        reply_subject = f"Re: {subject}" if not subject.lower().startswith("re:") else subject
        return await IntegrationsService.send_email(db, user_id, sender, reply_subject, body)

    @staticmethod
    async def archive_email(
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: str,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Gmail is not connected."}
        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {"success": True, "message_id": message_id, "status": "archived"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{GMAIL_MESSAGES_URL}/{message_id}/modify",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"removeLabelIds": ["INBOX"]},
                )
                return {"success": resp.status_code == 200, "message_id": message_id}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # GOOGLE CALENDAR CAPABILITIES
    # =========================================================================

    @staticmethod
    async def list_google_calendar_events(
        db: AsyncSession,
        user_id: uuid.UUID,
        time_min: Optional[str] = None,
        time_max: Optional[str] = None,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Calendar is not connected."}

        app_cred = _parse_app_password_cred(token)
        if app_cred:
            ics_url = app_cred.get("calendar_ics_url")
            if not ics_url:
                return {"success": False, "error": "No Google Calendar iCal feed URL configured for this App Password connection."}
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(ics_url)
                    if resp.status_code != 200:
                        return {"success": False, "error": f"iCal feed returned HTTP {resp.status_code}"}
                    events = _parse_ics_events(resp.text)
                    return {"success": True, "count": len(events), "events": events}
            except Exception as exc:
                return {"success": False, "error": f"Failed fetching iCal calendar feed: {exc}"}

        now = datetime.now(timezone.utc)
        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            mock_events = [
                {
                    "id": "cal-001",
                    "title": "DBMS Capstone Project Lab Review",
                    "start": (now + timedelta(hours=2)).isoformat(),
                    "end": (now + timedelta(hours=3, minutes=30)).isoformat(),
                    "attendees": ["prof.sharma@university.edu"],
                    "location": "Lab 4B",
                },
                {
                    "id": "cal-002",
                    "title": "Machine Learning Study Circle",
                    "start": (now + timedelta(days=1, hours=4)).isoformat(),
                    "end": (now + timedelta(days=1, hours=6)).isoformat(),
                    "attendees": ["studygroup@lifesync.ai"],
                    "location": "Online Meet",
                },
            ]
            return {"success": True, "count": len(mock_events), "events": mock_events}

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                params = {"singleEvents": "true", "orderBy": "startTime"}
                if time_min:
                    params["timeMin"] = time_min
                if time_max:
                    params["timeMax"] = time_max
                resp = await client.get(
                    CALENDAR_EVENTS_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                if resp.status_code == 200:
                    items = resp.json().get("items", [])
                    events = []
                    for it in items:
                        events.append({
                            "id": it.get("id"),
                            "title": it.get("summary", "Untitled Event"),
                            "start": it.get("start", {}).get("dateTime") or it.get("start", {}).get("date"),
                            "end": it.get("end", {}).get("dateTime") or it.get("end", {}).get("date"),
                            "attendees": [a.get("email") for a in it.get("attendees", []) if a.get("email")],
                            "location": it.get("location"),
                        })
                    return {"success": True, "count": len(events), "events": events}
                return {"success": False, "error": f"Calendar API error: {resp.text}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @staticmethod
    async def create_google_calendar_event(
        db: AsyncSession,
        user_id: uuid.UUID,
        title: str,
        start_time: str,
        end_time: str,
        description: str = "",
        attendees: Optional[List[str]] = None,
        location: str = "",
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Calendar is not connected."}

        app_cred = _parse_app_password_cred(token)
        if app_cred:
            return {
                "success": False,
                "error": "Creating outbound Google Calendar events requires Google OAuth2 (App Password mode supports read-only iCal sync).",
            }

        event_body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start_time},
            "end": {"dateTime": end_time},
        }
        if location:
            event_body["location"] = location
        if attendees:
            event_body["attendees"] = [{"email": a} for a in attendees]

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {
                "success": True,
                "event_id": f"event-{uuid.uuid4().hex[:8]}",
                "title": title,
                "start": start_time,
                "end": end_time,
                "attendees": attendees or [],
                "status": "scheduled_in_simulation",
            }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    CALENDAR_EVENTS_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=event_body,
                )
                if resp.status_code in (200, 201):
                    data = resp.json()
                    return {
                        "success": True,
                        "event_id": data.get("id"),
                        "title": title,
                        "start": start_time,
                        "end": end_time,
                        "html_link": data.get("htmlLink"),
                    }
                return {"success": False, "error": f"Calendar event creation failed: {resp.text}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @staticmethod
    async def check_calendar_conflicts(
        db: AsyncSession,
        user_id: uuid.UUID,
        start_time: str,
        end_time: str,
    ) -> Dict[str, Any]:
        events_res = await IntegrationsService.list_google_calendar_events(
            db, user_id, time_min=start_time, time_max=end_time
        )
        if not events_res.get("success"):
            return {"has_conflicts": False, "conflicts": []}
        events = events_res.get("events", [])
        return {"has_conflicts": len(events) > 0, "conflicts": events}

    # =========================================================================
    # GOOGLE DRIVE & DOCS CAPABILITIES
    # =========================================================================

    @staticmethod
    async def search_drive_files(
        db: AsyncSession,
        user_id: uuid.UUID,
        query: str = "",
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Drive is not connected."}

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            mock_files = [
                {"id": "doc-01", "name": "LifeSync AI Technical Architecture", "mimeType": "application/vnd.google-apps.document"},
                {"id": "doc-02", "name": "Placement Preparation Checklist", "mimeType": "application/vnd.google-apps.document"},
                {"id": "sheet-01", "name": "Sprint 3 Milestones & Deliverables", "mimeType": "application/vnd.google-apps.spreadsheet"},
            ]
            q_low = query.lower()
            filtered = [f for f in mock_files if not q_low or q_low in f["name"].lower()]
            return {"success": True, "status": "success", "count": len(filtered), "files": filtered}


        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                params = {"pageSize": 10, "fields": "files(id, name, mimeType, modifiedTime)"}
                if query:
                    params["q"] = f"name contains '{query}'"
                resp = await client.get(
                    DRIVE_FILES_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                if resp.status_code == 200:
                    return {"success": True, "files": resp.json().get("files", [])}
                return {"success": False, "error": resp.text}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @staticmethod
    async def create_google_doc(
        db: AsyncSession,
        user_id: uuid.UUID,
        title: str,
        content: str = "",
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Docs is not connected."}

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            doc_id = f"doc-{uuid.uuid4().hex[:8]}"
            try:
                from app.models.ai_system import KnowledgeDocument
                k_doc = KnowledgeDocument(
                    user_id=user_id,
                    title=title,
                    content=content or f"Google Doc: {title}\nGenerated by LifeSync AI Document Agent.",
                    role_context="personal",
                    chunk_index=0,
                    metadata_json={"document_id": doc_id, "mode": "simulation", "source": "google_docs"},
                )
                db.add(k_doc)
                await db.commit()
            except Exception as exc:
                logger.exception("Failed saving simulated Google Doc record: %s", exc)
                await db.rollback()
                return {"success": False, "error": f"Failed saving document metadata: {exc}"}

            return {
                "success": True,
                "document_id": doc_id,
                "title": title,
                "status": "created",
                "document_url": f"https://docs.google.com/document/d/{doc_id}/edit",
                "content_preview": content[:200],
            }


        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                # 1. Create document
                resp = await client.post(
                    DOCS_BASE_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"title": title},
                )
                if resp.status_code != 200:
                    return {"success": False, "error": f"Failed to create doc: {resp.text}"}
                doc_id = resp.json().get("documentId")

                # 2. Append content if provided
                if content:
                    await client.post(
                        f"{DOCS_BASE_URL}/{doc_id}:batchUpdate",
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                        json={
                            "requests": [
                                {
                                    "insertText": {
                                        "location": {"index": 1},
                                        "text": content,
                                    }
                                }
                            ]
                        },
                    )
                return {"success": True, "document_id": doc_id, "title": title}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # GOOGLE SHEETS CAPABILITIES
    # =========================================================================

    @staticmethod
    async def create_google_sheet(
        db: AsyncSession,
        user_id: uuid.UUID,
        title: str,
        headers: List[str],
        initial_rows: Optional[List[List[Any]]] = None,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Sheets is not connected."}

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            return {
                "success": True,
                "spreadsheet_id": f"sheet-{uuid.uuid4().hex[:8]}",
                "title": title,
                "headers": headers,
                "rows_added": len(initial_rows or []),
                "status": "created",
            }


        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    SHEETS_BASE_URL,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"properties": {"title": title}},
                )
                if resp.status_code != 200:
                    return {"success": False, "error": resp.text}
                sheet_id = resp.json().get("spreadsheetId")
                return {"success": True, "spreadsheet_id": sheet_id, "title": title}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # GOOGLE TASKS SYNCHRONIZATION
    # =========================================================================

    @staticmethod
    async def sync_google_tasks_with_db(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        token = await IntegrationsService.get_valid_google_token(db, user_id)
        if not token:
            return {"success": False, "error": "Google Tasks is not connected."}

        if _parse_app_password_cred(token):
            return {"success": True, "synced_count": 0, "status": "app_password_mode"}

        if token.startswith("mock-token") and not _is_allowed_dev_mock(token, "mock-token"):
            return {"success": False, "error": "Mock integration tokens are disabled."}

        if _is_allowed_dev_mock(token, "mock-token"):
            # Create a sample synced task in DB if none exists
            stmt = select(Task).where(Task.user_id == user_id, Task.created_by_agent == "GoogleTasksSync")
            res = await db.execute(stmt)
            existing = res.scalars().all()
            if not existing:
                t = Task(
                    user_id=user_id,
                    title="Google Tasks: Final Review Checklist",
                    role_context="personal",
                    priority="high",
                    estimated_minutes=45,
                    created_by_agent="GoogleTasksSync",
                )
                db.add(t)
                await db.commit()
                return {"success": True, "synced_count": 1, "status": "synced_in_simulation"}
            return {"success": True, "synced_count": len(existing), "status": "up_to_date"}

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    TASKS_BASE_URL,
                    headers={"Authorization": f"Bearer {token}"},
                )
                if resp.status_code == 200:
                    items = resp.json().get("items", [])
                    count = 0
                    for item in items:
                        t = Task(
                            user_id=user_id,
                            title=item.get("title", "Google Task"),
                            description=item.get("notes"),
                            role_context="personal",
                            priority="medium",
                            created_by_agent="GoogleTasksSync",
                        )
                        db.add(t)
                        count += 1
                    await db.commit()
                    return {"success": True, "synced_count": count}
                return {"success": False, "error": resp.text}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ==========================================
    # MICROSOFT OUTLOOK & GRAPH API INTEGRATION
    # ==========================================
    @staticmethod
    def get_microsoft_auth_url(state: str, code_challenge: Optional[str] = None) -> str:
        client_id = getattr(settings, "MICROSOFT_CLIENT_ID", "")
        redirect_uri = getattr(settings, "MICROSOFT_REDIRECT_URI", "http://localhost:5173/integrations/callback")
        scope_str = "%20".join(DEFAULT_MICROSOFT_SCOPES)
        url = (
            f"{MICROSOFT_AUTH_URL}?client_id={client_id}"
            f"&response_type=code"
            f"&redirect_uri={redirect_uri}"
            f"&response_mode=query"
            f"&scope={scope_str}"
            f"&state={state}"
        )
        if code_challenge:
            url += f"&code_challenge={code_challenge}&code_challenge_method=S256"
        return url

    @staticmethod
    async def exchange_microsoft_code(
        db: AsyncSession,
        user_id: uuid.UUID,
        code: str,
        code_verifier: Optional[str] = None,
    ) -> Dict[str, Any]:
        integration = await IntegrationsService.get_or_create_integration(db, user_id, "microsoft")
        client_secret = getattr(settings, "MICROSOFT_CLIENT_SECRET", "")
        client_id = getattr(settings, "MICROSOFT_CLIENT_ID", "")

        if not client_secret or not client_id:
            if not settings.is_production and settings.ALLOW_DEV_MOCKS:
                integration.status = "connected"
                integration.account_email = "connected-user@outlook.com"
                integration.access_token = encrypt_secret(f"mock-ms-token-{code[:12]}")
                integration.refresh_token = encrypt_secret("mock-ms-refresh-token")
                integration.scopes = DEFAULT_MICROSOFT_SCOPES
                integration.token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
                integration.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "service": "microsoft",
                    "email": integration.account_email,
                    "message": "Connected in explicit dev-mock mode.",
                }
            return {"success": False, "error": "Microsoft OAuth client credentials are not configured."}

        redirect_uri = getattr(settings, "MICROSOFT_REDIRECT_URI", "http://localhost:5173/integrations/callback")
        token_payload = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "scope": " ".join(DEFAULT_MICROSOFT_SCOPES),
        }
        if code_verifier:
            token_payload["code_verifier"] = code_verifier

        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(MICROSOFT_TOKEN_URL, data=token_payload)
            if token_resp.status_code != 200:
                integration.status = "error"
                await db.commit()
                return {"success": False, "error": f"Microsoft OAuth exchange failed: {token_resp.text}"}

            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")
            expires_in = token_data.get("expires_in", 3600)

            me_resp = await client.get(
                f"{MICROSOFT_GRAPH_BASE}/me",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            user_email = (
                me_resp.json().get("mail") or me_resp.json().get("userPrincipalName")
                if me_resp.status_code == 200
                else None
            )

            integration.status = "connected"
            integration.account_email = user_email or "outlook-user@outlook.com"
            integration.access_token = encrypt_secret(access_token)
            if refresh_token:
                integration.refresh_token = encrypt_secret(refresh_token)
            integration.token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            integration.scopes = DEFAULT_MICROSOFT_SCOPES
            integration.last_synced_at = datetime.now(timezone.utc)
            await db.commit()
            return {"success": True, "service": "microsoft", "email": integration.account_email}

    @staticmethod
    async def get_valid_microsoft_token(db: AsyncSession, user_id: uuid.UUID) -> Optional[str]:
        if db is None:
            return None
        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.service == "microsoft",
            UserIntegration.status == "connected",
        )
        res = await db.execute(stmt)
        rec = res.scalar_one_or_none()
        if not rec or not rec.access_token:
            return None

        decrypted_access = decrypt_secret(rec.access_token)
        decrypted_refresh = decrypt_secret(rec.refresh_token)
        if not decrypted_access:
            return None

        if decrypted_access.startswith("mock-ms-token"):
            if not _is_allowed_dev_mock(decrypted_access, "mock-ms-token"):
                return None
            return decrypted_access

        now = datetime.now(timezone.utc)
        if rec.token_expires_at and rec.token_expires_at <= now + timedelta(minutes=5):
            if not decrypted_refresh:
                return None
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    MICROSOFT_TOKEN_URL,
                    data={
                        "client_id": getattr(settings, "MICROSOFT_CLIENT_ID", ""),
                        "client_secret": getattr(settings, "MICROSOFT_CLIENT_SECRET", ""),
                        "refresh_token": decrypted_refresh,
                        "grant_type": "refresh_token",
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    decrypted_access = data.get("access_token")
                    rec.access_token = encrypt_secret(decrypted_access)
                    rec.token_expires_at = now + timedelta(seconds=data.get("expires_in", 3600))
                    await db.commit()
                else:
                    return None
        return decrypted_access

    # ==========================================
    # UNIFIED EMAIL WORKSPACE ENGINE
    # ==========================================
    @staticmethod
    async def get_active_email_provider(db: AsyncSession, user_id: uuid.UUID) -> Dict[str, Any]:
        """Detect active connected email provider (Google, Microsoft, or None)."""
        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.service.in_(["google", "microsoft"]),
            UserIntegration.status == "connected",
        )
        res = await db.execute(stmt)
        connected = res.scalars().all()
        if not connected:
            return {"connected": False, "provider": None, "account_email": None}
        primary = connected[0]
        return {
            "connected": True,
            "provider": primary.service,
            "account_email": primary.account_email,
            "providers": [c.service for c in connected],
        }

    @staticmethod
    async def fetch_unified_emails(
        db: AsyncSession,
        user_id: uuid.UUID,
        folder: str = "inbox",
        query: str = "",
        page: int = 1,
        page_size: int = 15,
    ) -> Dict[str, Any]:
        """Fetch real emails from active connected Google or Microsoft provider; return disconnected status otherwise."""
        provider_info = await IntegrationsService.get_active_email_provider(db, user_id)
        provider = provider_info.get("provider")

        if not provider_info.get("connected") or not provider:
            return {
                "success": True,
                "connected": False,
                "provider": "none",
                "account_email": None,
                "folder": folder,
                "page": page,
                "page_size": page_size,
                "total_count": 0,
                "unread_count": 0,
                "important_count": 0,
                "messages": [],
                "message": "No email provider connected. Connect Google Workspace or Microsoft Outlook in Integrations.",
            }

        messages: List[Dict[str, Any]] = []
        fetch_error: Optional[str] = None

        if provider == "google":
            token = await IntegrationsService.get_valid_google_token(db, user_id)
            app_cred = _parse_app_password_cred(token)
            if app_cred:
                imap_msgs, imap_err = await asyncio.to_thread(
                    _fetch_gmail_imap_sync,
                    app_cred["email"],
                    app_cred["app_password"],
                    folder,
                    query,
                    min(page_size, 25),
                )
                if imap_err:
                    fetch_error = imap_err
                else:
                    messages = imap_msgs or []
            elif not token or token.startswith("mock-token"):
                if not settings.is_production and settings.ALLOW_DEV_MOCKS and token and token.startswith("mock-token"):
                    # Only when explicit ALLOW_DEV_MOCKS=true in dev
                    messages = []
                else:
                    return {
                        "success": False,
                        "connected": False,
                        "provider": "google",
                        "account_email": provider_info.get("account_email"),
                        "folder": folder,
                        "page": page,
                        "page_size": page_size,
                        "total_count": 0,
                        "unread_count": 0,
                        "important_count": 0,
                        "messages": [],
                        "error": "Google OAuth token is unavailable or invalid. Please reconnect Google Workspace.",
                    }
            else:
                try:
                    q_parts = []
                    f_low = folder.lower()
                    if f_low == "unread":
                        q_parts.append("is:unread")
                    elif f_low == "important":
                        q_parts.append("is:important")
                    elif f_low == "sent":
                        q_parts.append("in:sent")
                    elif f_low == "drafts":
                        q_parts.append("in:drafts")
                    else:
                        q_parts.append("in:inbox")
                    if query:
                        q_parts.append(query)

                    async with httpx.AsyncClient(timeout=12.0) as client:
                        list_resp = await client.get(
                            GMAIL_MESSAGES_URL,
                            headers={"Authorization": f"Bearer {token}"},
                            params={"q": " ".join(q_parts), "maxResults": min(page_size, 25)},
                        )
                        if list_resp.status_code != 200:
                            fetch_error = f"Gmail API returned HTTP {list_resp.status_code}"
                        else:
                            raw_refs = list_resp.json().get("messages", [])
                            for ref in raw_refs[:page_size]:
                                detail_resp = await client.get(
                                    f"{GMAIL_MESSAGES_URL}/{ref['id']}",
                                    headers={"Authorization": f"Bearer {token}"},
                                    params={"format": "metadata", "metadataHeaders": ["Subject", "From", "To", "Date"]},
                                )
                                if detail_resp.status_code == 200:
                                    d = detail_resp.json()
                                    hdrs = {
                                        h["name"].lower(): h["value"]
                                        for h in d.get("payload", {}).get("headers", [])
                                    }
                                    labels = d.get("labelIds", [])
                                    messages.append({
                                        "id": d["id"],
                                        "thread_id": d.get("threadId", d["id"]),
                                        "sender": hdrs.get("from", "unknown"),
                                        "sender_name": hdrs.get("from", "unknown").split("<")[0].strip().strip('"'),
                                        "recipient": hdrs.get("to", provider_info.get("account_email") or ""),
                                        "subject": hdrs.get("subject", "(No Subject)"),
                                        "snippet": d.get("snippet", ""),
                                        "body": d.get("snippet", ""),
                                        "date": hdrs.get("date", datetime.now(timezone.utc).isoformat()),
                                        "is_read": "UNREAD" not in labels,
                                        "is_starred": "STARRED" in labels,
                                        "folder": f_low,
                                        "labels": labels,
                                        "has_attachments": False,
                                        "attachments": [],
                                        "source_provider": "google",
                                    })
                except Exception as exc:
                    fetch_error = f"Failed to fetch Gmail messages: {exc}"

        elif provider == "microsoft":
            token = await IntegrationsService.get_valid_microsoft_token(db, user_id)
            if not token or token.startswith("mock-ms-token"):
                return {
                    "success": False,
                    "connected": False,
                    "provider": "microsoft",
                    "account_email": provider_info.get("account_email"),
                    "folder": folder,
                    "page": page,
                    "page_size": page_size,
                    "total_count": 0,
                    "unread_count": 0,
                    "important_count": 0,
                    "messages": [],
                    "error": "Microsoft OAuth token unavailable. Please reconnect Microsoft Outlook.",
                }
            try:
                async with httpx.AsyncClient(timeout=12.0) as client:
                    params: Dict[str, Any] = {"$top": min(page_size, 25), "$orderby": "receivedDateTime DESC"}
                    if query:
                        params["$search"] = f'"{query}"'
                    ms_resp = await client.get(
                        MICROSOFT_MESSAGES_URL,
                        headers={"Authorization": f"Bearer {token}"},
                        params=params,
                    )
                    if ms_resp.status_code != 200:
                        fetch_error = f"Microsoft Graph returned HTTP {ms_resp.status_code}"
                    else:
                        for item in ms_resp.json().get("value", []):
                            from_obj = item.get("from", {}).get("emailAddress", {})
                            messages.append({
                                "id": item["id"],
                                "thread_id": item.get("conversationId", item["id"]),
                                "sender": from_obj.get("address", "unknown"),
                                "sender_name": from_obj.get("name", from_obj.get("address", "unknown")),
                                "recipient": provider_info.get("account_email") or "",
                                "subject": item.get("subject", "(No Subject)"),
                                "snippet": item.get("bodyPreview", ""),
                                "body": item.get("body", {}).get("content", item.get("bodyPreview", "")),
                                "date": item.get("receivedDateTime", datetime.now(timezone.utc).isoformat()),
                                "is_read": bool(item.get("isRead", False)),
                                "is_starred": item.get("importance") == "high",
                                "folder": folder.lower(),
                                "labels": ["IMPORTANT"] if item.get("importance") == "high" else [],
                                "has_attachments": bool(item.get("hasAttachments", False)),
                                "attachments": [],
                                "source_provider": "microsoft",
                            })
            except Exception as exc:
                fetch_error = f"Failed to fetch Microsoft messages: {exc}"

        unread_count = sum(1 for m in messages if not m.get("is_read"))
        important_count = sum(1 for m in messages if m.get("is_starred") or "IMPORTANT" in m.get("labels", []))

        return {
            "success": fetch_error is None,
            "connected": fetch_error is None,
            "provider": provider,
            "account_email": provider_info.get("account_email"),
            "folder": folder,
            "page": page,
            "page_size": page_size,
            "total_count": len(messages),
            "unread_count": unread_count,
            "important_count": important_count,
            "messages": messages,
            **({"error": fetch_error} if fetch_error else {}),
        }

    @staticmethod
    async def get_email_details(
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: str,
    ) -> Dict[str, Any]:
        """Fetch full email content and extract action items from genuine message body."""
        res = await IntegrationsService.fetch_unified_emails(db, user_id, folder="inbox", page_size=25)
        if not res.get("connected"):
            return {"success": False, "error": res.get("error") or res.get("message") or "Email provider not connected."}

        found = next((m for m in res.get("messages", []) if m["id"] == message_id), None)
        if not found:
            return {"success": False, "error": f"Message '{message_id}' not found in synchronized mailbox."}

        action_items: List[str] = []
        deadlines: List[Dict[str, str]] = []
        body_lower = found.get("body", "").lower()
        for line in found.get("body", "").splitlines():
            line_low = line.lower().strip()
            if any(k in line_low for k in ("deadline", "due by", "submit", "before ", "action required")) and len(line.strip()) > 8:
                action_items.append(line.strip()[:140])
                deadlines.append({"title": found.get("subject", "Email Task")[:80], "deadline": "Check email"})
                if len(action_items) >= 3:
                    break

        return {
            "success": True,
            "email": found,
            "action_items": action_items,
            "deadlines": deadlines,
        }

    @staticmethod
    async def extract_tasks_from_email_content(
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: str,
        custom_title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Email-to-Task Automation: Extracts commitments, avoids duplicate tasks, and links source email."""
        details = await IntegrationsService.get_email_details(db, user_id, message_id)
        if not details.get("success"):
            return details
        email_data = details.get("email", {})
        action_items = details.get("action_items", [])
        subject = email_data.get("subject", "Email Action")

        created_tasks = []
        now = datetime.now(timezone.utc)

        # Base item to create
        items_to_process = action_items if action_items else [f"Follow up on: {subject}"]
        if custom_title:
            items_to_process = [custom_title]

        for item_text in items_to_process:
            # Check duplicate prevention
            stmt = select(Task).where(
                Task.user_id == user_id,
                Task.title == item_text,
                Task.status.in_(["todo", "in_progress"]),
            )
            res = await db.execute(stmt)
            existing = res.scalar_one_or_none()
            if existing:
                continue

            # Calculate reasonable due date
            due = now + timedelta(days=2)
            if "tomorrow" in item_text.lower():
                due = now + timedelta(days=1)
            elif "friday" in item_text.lower():
                days_ahead = (4 - now.weekday()) % 7 or 7
                due = now + timedelta(days=days_ahead)

            task_priority = (
                "high"
                if any(w in item_text.lower() for w in ["deadline", "urgent", "submit", "exam"])
                else "medium"
            )
            task_id = uuid.uuid4()
            task = Task(
                id=task_id,
                user_id=user_id,
                title=item_text,
                description=f"Automated from email: '{subject}' (From: {email_data.get('sender')})",
                role_context="personal",
                priority=task_priority,
                status="todo",
                due_date=due,
                estimated_minutes=45,
                tags=["email-derived", "automated"],
                created_by_agent="EmailAgent",
            )
            db.add(task)
            created_tasks.append({
                "id": str(task_id),
                "title": item_text,
                "priority": task_priority,
                "due_date": due.isoformat() if due else None,
            })

        await db.commit()

        return {
            "success": True,
            "source_email_id": message_id,
            "source_subject": subject,
            "created_count": len(created_tasks),
            "tasks": created_tasks,
            "message": f"Successfully extracted and created {len(created_tasks)} tasks from email.",
        }

    @staticmethod
    async def get_email_intelligence_summary(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Widget data for the Command Center computed strictly from connected real email messages."""
        emails_res = await IntegrationsService.fetch_unified_emails(db, user_id, folder="inbox", page_size=10)
        if not emails_res.get("connected"):
            return {
                "connected": False,
                "unread_count": 0,
                "important_count": 0,
                "unread_important_messages": [],
                "emails_needing_reply": [],
                "extracted_deadlines": [],
                "connected_provider": emails_res.get("provider", "none"),
                "account_email": None,
            }

        messages = emails_res.get("messages", [])
        unread_important = [m for m in messages if not m.get("is_read") and (m.get("is_starred") or "IMPORTANT" in m.get("labels", []))]
        needing_replies = [
            m for m in messages
            if any(w in m.get("subject", "").lower() or w in m.get("snippet", "").lower() for w in ["deadline", "review", "sync", "urgent"])
        ]
        extracted_deadlines = [
            {
                "subject": m.get("subject", ""),
                "deadline": m.get("date", ""),
                "sender": m.get("sender_name") or m.get("sender", ""),
                "urgency": "high" if m.get("is_starred") else "medium",
            }
            for m in needing_replies[:3]
        ]

        return {
            "connected": True,
            "unread_count": emails_res.get("unread_count", 0),
            "important_count": emails_res.get("important_count", 0),
            "unread_important_messages": unread_important[:3],
            "emails_needing_reply": needing_replies[:3],
            "extracted_deadlines": extracted_deadlines,
            "connected_provider": emails_res.get("provider", "none"),
            "account_email": emails_res.get("account_email"),
        }

    @staticmethod
    async def _upsert_external_calendar_events(
        db: AsyncSession,
        user_id: uuid.UUID,
        events: List[Dict[str, Any]],
        source_name: str,
    ) -> Dict[str, Any]:
        """Deduplicated external calendar upsert shared by Google Calendar and Microsoft Outlook."""
        from app.models.calendar import CalendarEvent

        inserted = 0
        updated = 0
        for ev in events:
            ext_id = ev.get("id")
            if not ext_id:
                continue
            raw_start_val = ev.get("start")
            raw_end_val = ev.get("end")
            raw_start = (
                (raw_start_val.get("dateTime") or raw_start_val.get("date"))
                if isinstance(raw_start_val, dict)
                else raw_start_val
            )
            raw_end = (
                (raw_end_val.get("dateTime") or raw_end_val.get("date"))
                if isinstance(raw_end_val, dict)
                else raw_end_val
            )
            if not raw_start or not raw_end:
                continue
            try:
                s_dt = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
                e_dt = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00"))
                if s_dt.tzinfo is None:
                    s_dt = s_dt.replace(tzinfo=timezone.utc)
                if e_dt.tzinfo is None:
                    e_dt = e_dt.replace(tzinfo=timezone.utc)
                if e_dt <= s_dt:
                    e_dt = s_dt + timedelta(hours=1)
            except (ValueError, TypeError) as exc:
                logger.warning("Skipping unparseable %s event %s: %s", source_name, ext_id, exc)
                continue

            existing = (
                await db.execute(
                    select(CalendarEvent).where(
                        CalendarEvent.user_id == user_id,
                        CalendarEvent.external_event_id == str(ext_id),
                    )
                )
            ).scalar_one_or_none()

            summary = str(ev.get("title") or ev.get("summary") or ev.get("subject") or "External Event")[:255]
            if existing:
                if existing.title != summary or existing.start_time != s_dt or existing.end_time != e_dt:
                    existing.title = summary
                    existing.start_time = s_dt
                    existing.end_time = e_dt
                    updated += 1
            else:
                db.add(
                    CalendarEvent(
                        user_id=user_id,
                        title=summary,
                        event_type="meeting",
                        start_time=s_dt,
                        end_time=e_dt,
                        is_locked=True,
                        external_event_id=str(ext_id),
                        source=source_name,
                    )
                )
                inserted += 1

        await db.commit()
        return {"success": True, "inserted": inserted, "updated": updated, "synced": inserted + updated}

    @staticmethod
    async def sync_google_calendar_to_db(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Deduplicated Google Calendar synchronization into local CalendarEvent records."""
        cal_res = await IntegrationsService.list_google_calendar_events(db, user_id)
        if not (cal_res.get("success") or cal_res.get("connected")):
            return {"success": False, "error": cal_res.get("error", "Google Calendar not connected."), "synced": 0}

        return await IntegrationsService._upsert_external_calendar_events(
            db, user_id, cal_res.get("events", []), source_name="google_calendar"
        )

    @staticmethod
    async def sync_microsoft_calendar_to_db(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Synchronize Microsoft Outlook / Graph calendar events into local CalendarEvent records."""
        token = await IntegrationsService.get_valid_microsoft_token(db, user_id)
        if not token:
            return {"success": False, "error": "Microsoft Outlook is not connected or token expired.", "synced": 0}

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    MICROSOFT_EVENTS_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    params={"$top": 50, "$select": "id,subject,start,end"},
                )
                if resp.status_code != 200:
                    return {"success": False, "error": f"Microsoft Graph returned HTTP {resp.status_code}: {resp.text[:200]}", "synced": 0}
                raw_items = resp.json().get("value", [])
                return await IntegrationsService._upsert_external_calendar_events(
                    db, user_id, raw_items, source_name="microsoft_calendar"
                )
        except Exception as exc:
            logger.exception("Microsoft calendar sync failed: %s", exc)
            return {"success": False, "error": f"Microsoft calendar sync failed: {exc}", "synced": 0}

    # ==========================================
    # GITHUB INTEGRATION (OAuth2 + PAT + Issues Sync)
    # ==========================================
    @staticmethod
    def get_github_auth_url(state: str) -> str:
        from urllib.parse import quote
        client_id = getattr(settings, "GITHUB_CLIENT_ID", "")
        redirect_uri = quote(getattr(settings, "GITHUB_REDIRECT_URI", "http://localhost:5173/integrations/callback"), safe="")
        scope_str = quote(" ".join(DEFAULT_GITHUB_SCOPES), safe="")
        return f"{GITHUB_AUTH_URL}?client_id={client_id}&redirect_uri={redirect_uri}&scope={scope_str}&state={state}"

    @staticmethod
    async def connect_github_public_username(
        db: AsyncSession,
        user_id: uuid.UUID,
        username: str,
    ) -> Dict[str, Any]:
        """Verify a GitHub username live via api.github.com/users/{username} for read-only public sync."""
        clean_user = (username or "").strip().lstrip("@")
        if not clean_user or "/" in clean_user or len(clean_user) > 80:
            return {"success": False, "error": "Enter a valid GitHub username (without URLs or slashes)."}

        headers = {"Accept": "application/vnd.github+json", "User-Agent": "LifeSync-AI/5.0"}
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(f"{GITHUB_API_BASE}/users/{clean_user}", headers=headers)
                if resp.status_code != 200:
                    return {"success": False, "error": f"GitHub user '@{clean_user}' not found (HTTP {resp.status_code})."}
                profile = resp.json()
                login = profile.get("login") or clean_user

                integration = await IntegrationsService.get_or_create_integration(db, user_id, "github")
                integration.status = "connected"
                integration.account_email = f"@{login}"
                integration.access_token = encrypt_secret(f"public:{login}")
                integration.scopes = ["public_repo:read"]
                integration.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "service": "github",
                    "login": login,
                    "mode": "public_username",
                    "email": integration.account_email,
                }
        except Exception as exc:
            return {"success": False, "error": f"Could not reach GitHub API: {exc}"}

    @staticmethod
    async def connect_github_with_token(
        db: AsyncSession,
        user_id: uuid.UUID,
        token: str,
    ) -> Dict[str, Any]:
        """Validate a GitHub PAT or OAuth access token live against /user and persist it encrypted."""
        clean_token = (token or "").strip()
        if len(clean_token) < 10:
            return {"success": False, "error": "Invalid GitHub token format."}

        headers = {
            "Authorization": f"Bearer {clean_token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "LifeSync-AI/5.0",
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                user_resp = await client.get(f"{GITHUB_API_BASE}/user", headers=headers)
                if user_resp.status_code != 200:
                    return {"success": False, "error": f"GitHub rejected credentials (HTTP {user_resp.status_code})."}
                profile = user_resp.json()
                handle = profile.get("email") or profile.get("login") or "github-user"
                raw_scopes = user_resp.headers.get("X-OAuth-Scopes", "")
                scopes = [s.strip() for s in raw_scopes.split(",") if s.strip()] or DEFAULT_GITHUB_SCOPES

                integration = await IntegrationsService.get_or_create_integration(db, user_id, "github")
                integration.status = "connected"
                integration.account_email = str(handle)
                integration.access_token = encrypt_secret(clean_token)
                integration.scopes = scopes
                integration.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "service": "github",
                    "login": profile.get("login"),
                    "email": integration.account_email,
                    "scopes": scopes,
                }
        except Exception as exc:
            logger.exception("GitHub token verification error: %s", exc)
            return {"success": False, "error": f"Could not reach GitHub API: {exc}"}

    @staticmethod
    async def exchange_github_code(
        db: AsyncSession,
        user_id: uuid.UUID,
        code: str,
    ) -> Dict[str, Any]:
        client_id = getattr(settings, "GITHUB_CLIENT_ID", "")
        client_secret = getattr(settings, "GITHUB_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            return {"success": False, "error": "GitHub OAuth client credentials are not configured."}

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    GITHUB_TOKEN_URL,
                    headers={"Accept": "application/json"},
                    json={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code": code,
                        "redirect_uri": getattr(settings, "GITHUB_REDIRECT_URI", "http://localhost:5173/integrations/callback"),
                    },
                )
                if resp.status_code != 200:
                    return {"success": False, "error": f"GitHub OAuth exchange failed ({resp.status_code})."}
                data = resp.json()
                access_token = data.get("access_token")
                if not access_token:
                    return {"success": False, "error": data.get("error_description") or "No access token returned by GitHub."}
                return await IntegrationsService.connect_github_with_token(db, user_id, access_token)
        except Exception as exc:
            return {"success": False, "error": f"GitHub OAuth exchange error: {exc}"}

    @staticmethod
    async def sync_github_issues_to_db(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Synchronize assigned open GitHub issues/PRs into LifeSync Task rows without duplicates."""
        rec = (
            await db.execute(
                select(UserIntegration).where(
                    UserIntegration.user_id == user_id,
                    UserIntegration.service == "github",
                    UserIntegration.status == "connected",
                )
            )
        ).scalar_one_or_none()
        token = decrypt_secret(rec.access_token) if rec and rec.access_token else None
        if not token:
            return {"success": False, "error": "GitHub integration is not connected.", "synced": 0}

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if token.startswith("public:"):
                    gh_login = token.split(":", 1)[1].strip()
                    resp = await client.get(
                        f"{GITHUB_API_BASE}/search/issues",
                        headers={"Accept": "application/vnd.github+json", "User-Agent": "LifeSync-AI/5.0"},
                        params={"q": f"involves:{gh_login} is:open", "per_page": 25},
                    )
                    if resp.status_code != 200:
                        return {"success": False, "error": f"GitHub Search API returned HTTP {resp.status_code}", "synced": 0}
                    issues = resp.json().get("items", []) if isinstance(resp.json(), dict) else []
                else:
                    resp = await client.get(
                        f"{GITHUB_API_BASE}/issues",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/vnd.github+json",
                            "User-Agent": "LifeSync-AI/5.0",
                        },
                        params={"filter": "assigned", "state": "open", "per_page": 25},
                    )
                    if resp.status_code in (401, 403):
                        rec.status = "error"
                        await db.commit()
                        return {"success": False, "error": "GitHub token expired or unauthorized. Please reconnect.", "synced": 0}
                    if resp.status_code != 200:
                        return {"success": False, "error": f"GitHub API returned HTTP {resp.status_code}", "synced": 0}

                    issues = resp.json() if isinstance(resp.json(), list) else []
                existing_tasks = (
                    await db.execute(select(Task).where(Task.user_id == user_id, Task.created_by_agent == "GitHubSync"))
                ).scalars().all()
                by_tag: Dict[str, Task] = {}
                for t in existing_tasks:
                    for tg in (t.tags or []):
                        if isinstance(tg, str) and tg.startswith("gh:"):
                            by_tag[tg] = t

                inserted = 0
                updated = 0
                for issue in issues:
                    repo_full = (
                        ((issue.get("repository") or {}).get("full_name"))
                        or (
                            "/".join(str(issue.get("repository_url", "")).split("/")[-2:])
                            if issue.get("repository_url")
                            else "repo"
                        )
                    )
                    num = issue.get("number")
                    tag = f"gh:{repo_full}#{num}"
                    title = f"[{repo_full.split('/')[-1]} #{num}] {str(issue.get('title') or 'Issue')}"[:255]
                    labels = [str((lb or {}).get("name", "")).lower() for lb in issue.get("labels", [])]
                    priority = "high" if any(k in labels for k in ("urgent", "critical", "p0", "bug")) else "medium"
                    desc = f"{issue.get('html_url', '')}\n\n{str(issue.get('body') or '')[:1000]}".strip()

                    if tag in by_tag:
                        task = by_tag[tag]
                        if task.title != title or task.priority != priority:
                            task.title = title
                            task.priority = priority
                            updated += 1
                    else:
                        db.add(
                            Task(
                                user_id=user_id,
                                title=title,
                                description=desc,
                                role_context="professional",
                                category="GitHub",
                                tags=["github", tag],
                                priority=priority,
                                status="todo",
                                created_by_agent="GitHubSync",
                            )
                        )
                        inserted += 1

                rec.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {"success": True, "inserted": inserted, "updated": updated, "synced": inserted + updated}
        except Exception as exc:
            logger.exception("GitHub issue sync error: %s", exc)
            return {"success": False, "error": f"GitHub sync failed: {exc}", "synced": 0}

    # ==========================================
    # NOTION INTEGRATION (OAuth2 + Internal Token + RAG Sync)
    # ==========================================
    @staticmethod
    def get_notion_auth_url(state: str) -> str:
        from urllib.parse import quote
        client_id = getattr(settings, "NOTION_CLIENT_ID", "")
        redirect_uri = quote(getattr(settings, "NOTION_REDIRECT_URI", "http://localhost:5173/integrations/callback"), safe="")
        return f"{NOTION_AUTH_URL}?client_id={client_id}&response_type=code&owner=user&redirect_uri={redirect_uri}&state={state}"

    @staticmethod
    async def connect_notion_with_token(
        db: AsyncSession,
        user_id: uuid.UUID,
        token: str,
    ) -> Dict[str, Any]:
        """Validate a Notion Internal Integration Token or OAuth token live against /v1/users/me."""
        clean_token = (token or "").strip()
        if len(clean_token) < 10:
            return {"success": False, "error": "Invalid Notion integration token format."}

        headers = {
            "Authorization": f"Bearer {clean_token}",
            "Notion-Version": NOTION_VERSION,
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                me_resp = await client.get(f"{NOTION_API_BASE}/users/me", headers=headers)
                if me_resp.status_code != 200:
                    return {"success": False, "error": f"Notion rejected token (HTTP {me_resp.status_code})."}
                me_data = me_resp.json()
                bot_owner = ((me_data.get("bot") or {}).get("owner") or {}).get("user") or {}
                identity = (
                    (bot_owner.get("person") or {}).get("email")
                    or ((me_data.get("bot") or {}).get("workspace_name"))
                    or me_data.get("name")
                    or "Notion Workspace"
                )
                integration = await IntegrationsService.get_or_create_integration(db, user_id, "notion")
                integration.status = "connected"
                integration.account_email = str(identity)
                integration.access_token = encrypt_secret(clean_token)
                integration.scopes = DEFAULT_NOTION_SCOPES
                integration.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "service": "notion",
                    "workspace": (me_data.get("bot") or {}).get("workspace_name") or me_data.get("name"),
                    "email": integration.account_email,
                }
        except Exception as exc:
            logger.exception("Notion verification error: %s", exc)
            return {"success": False, "error": f"Could not reach Notion API: {exc}"}

    @staticmethod
    async def exchange_notion_code(
        db: AsyncSession,
        user_id: uuid.UUID,
        code: str,
    ) -> Dict[str, Any]:
        client_id = getattr(settings, "NOTION_CLIENT_ID", "")
        client_secret = getattr(settings, "NOTION_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            return {"success": False, "error": "Notion OAuth client credentials are not configured."}

        basic_auth = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    NOTION_TOKEN_URL,
                    headers={
                        "Authorization": f"Basic {basic_auth}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": getattr(settings, "NOTION_REDIRECT_URI", "http://localhost:5173/integrations/callback"),
                    },
                )
                if resp.status_code != 200:
                    return {"success": False, "error": f"Notion OAuth exchange failed ({resp.status_code})."}
                data = resp.json()
                access_token = data.get("access_token")
                if not access_token:
                    return {"success": False, "error": data.get("error") or "No access token returned by Notion."}
                return await IntegrationsService.connect_notion_with_token(db, user_id, access_token)
        except Exception as exc:
            return {"success": False, "error": f"Notion OAuth exchange error: {exc}"}

    @staticmethod
    def _extract_notion_title(page: Dict[str, Any]) -> str:
        props = page.get("properties") or {}
        for prop_val in props.values():
            if isinstance(prop_val, dict) and prop_val.get("type") == "title":
                parts = [str(rt.get("plain_text", "")) for rt in prop_val.get("title", [])]
                joined = "".join(parts).strip()
                if joined:
                    return joined[:200]
        return f"Notion Page {str(page.get('id', ''))[:8]}"

    @staticmethod
    def _extract_notion_block_text(blocks: List[Dict[str, Any]]) -> str:
        lines: List[str] = []
        for blk in blocks:
            b_type = blk.get("type")
            if not b_type or not isinstance(blk.get(b_type), dict):
                continue
            rich_texts = blk[b_type].get("rich_text") or []
            txt = "".join(str(rt.get("plain_text", "")) for rt in rich_texts).strip()
            if txt:
                lines.append(txt)
        return "\n".join(lines)

    @staticmethod
    async def sync_notion_pages_to_db(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Search accessible Notion pages, read block text, and ingest chunks into KnowledgeDocument RAG."""
        from app.ai.memory.rag_service import ingest_document

        rec = (
            await db.execute(
                select(UserIntegration).where(
                    UserIntegration.user_id == user_id,
                    UserIntegration.service == "notion",
                    UserIntegration.status == "connected",
                )
            )
        ).scalar_one_or_none()
        token = decrypt_secret(rec.access_token) if rec and rec.access_token else None
        if not token:
            return {"success": False, "error": "Notion integration is not connected.", "synced": 0}

        headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=18.0) as client:
                search_resp = await client.post(
                    f"{NOTION_API_BASE}/search",
                    headers=headers,
                    json={"filter": {"value": "page", "property": "object"}, "page_size": 20},
                )
                if search_resp.status_code in (401, 403):
                    rec.status = "error"
                    await db.commit()
                    return {"success": False, "error": "Notion token expired or unauthorized. Please reconnect.", "synced": 0}
                if search_resp.status_code != 200:
                    return {"success": False, "error": f"Notion API returned HTTP {search_resp.status_code}", "synced": 0}

                pages = search_resp.json().get("results", [])
                pages_ingested = 0
                chunks_total = 0
                for page in pages:
                    page_id = str(page.get("id") or "")
                    if not page_id:
                        continue
                    title = IntegrationsService._extract_notion_title(page)
                    blk_resp = await client.get(
                        f"{NOTION_API_BASE}/blocks/{page_id}/children",
                        headers=headers,
                        params={"page_size": 50},
                    )
                    block_text = ""
                    if blk_resp.status_code == 200:
                        block_text = IntegrationsService._extract_notion_block_text(blk_resp.json().get("results", []))
                    content = block_text or f"Notion Page: {title} ({page.get('url', '')})"
                    docs = await ingest_document(
                        db=db,
                        user_id=user_id,
                        title=title,
                        content=content,
                        role_context="personal",
                        metadata={
                            "source": "notion",
                            "notion_page_id": page_id,
                            "url": page.get("url"),
                        },
                    )
                    pages_ingested += 1
                    chunks_total += len(docs)

                rec.last_synced_at = datetime.now(timezone.utc)
                await db.commit()
                return {
                    "success": True,
                    "pages_synced": pages_ingested,
                    "chunks_ingested": chunks_total,
                    "synced": pages_ingested,
                }
        except Exception as exc:
            logger.exception("Notion sync failed: %s", exc)
            return {"success": False, "error": f"Notion sync failed: {exc}", "synced": 0}

    @staticmethod
    async def verify_connection(
        db: AsyncSession,
        user_id: uuid.UUID,
        service: str,
    ) -> Dict[str, Any]:
        """Live connection health check against the real upstream API or local endpoint."""
        rec = (
            await db.execute(
                select(UserIntegration).where(
                    UserIntegration.user_id == user_id,
                    UserIntegration.service == service,
                )
            )
        ).scalar_one_or_none()
        if not rec or rec.status != "connected" or not rec.access_token:
            return {"success": False, "connected": False, "error": f"{service} is not connected."}

        token = decrypt_secret(rec.access_token)
        if not token:
            return {"success": False, "connected": False, "error": f"{service} credentials could not be decrypted."}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                if service == "google":
                    valid_tok = await IntegrationsService.get_valid_google_token(db, user_id)
                    if not valid_tok:
                        return {"success": False, "connected": False, "error": "Google OAuth token expired or invalid."}
                    app_cred = _parse_app_password_cred(valid_tok)
                    if app_cred:
                        ok, err_msg = await asyncio.to_thread(_verify_gmail_imap_sync, app_cred["email"], app_cred["app_password"])
                        if not ok:
                            rec.status = "error"
                            await db.commit()
                            return {"success": False, "connected": False, "error": err_msg or "Gmail IMAP login failed."}
                        return {"success": True, "connected": True, "service": "google", "account_email": rec.account_email, "mode": "app_password"}
                    resp = await client.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {valid_tok}"})
                    ok = resp.status_code == 200
                elif service == "microsoft":
                    valid_tok = await IntegrationsService.get_valid_microsoft_token(db, user_id)
                    if not valid_tok:
                        return {"success": False, "connected": False, "error": "Microsoft OAuth token expired or invalid."}
                    resp = await client.get(f"{MICROSOFT_GRAPH_BASE}/me", headers={"Authorization": f"Bearer {valid_tok}"})
                    ok = resp.status_code == 200
                elif service == "github":
                    if token.startswith("public:"):
                        gh_login = token.split(":", 1)[1].strip()
                        resp = await client.get(
                            f"{GITHUB_API_BASE}/users/{gh_login}",
                            headers={"Accept": "application/vnd.github+json", "User-Agent": "LifeSync-AI/5.0"},
                        )
                    else:
                        resp = await client.get(
                            f"{GITHUB_API_BASE}/user",
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "LifeSync-AI/5.0"},
                        )
                    ok = resp.status_code == 200
                elif service == "notion":
                    resp = await client.get(
                        f"{NOTION_API_BASE}/users/me",
                        headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION},
                    )
                    ok = resp.status_code == 200
                else:
                    return {"success": False, "connected": False, "error": f"Verification unsupported for '{service}'."}

                if not ok:
                    rec.status = "error"
                    await db.commit()
                    return {"success": False, "connected": False, "error": f"{service} verification returned HTTP {resp.status_code}."}
                return {"success": True, "connected": True, "service": service, "account_email": rec.account_email}
        except Exception as exc:
            return {"success": False, "connected": False, "error": f"Verification request failed: {exc}"}

    @staticmethod
    async def extract_gmail_commitments_to_inbox(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Stage potential email commitments & deadlines into Universal Inbox without auto-creating Tasks."""
        from app.models.inbox import InboxItem
        from app.services.inbox_service import _deterministic_extract

        emails_res = await IntegrationsService.fetch_unified_emails(db, user_id, folder="inbox", page_size=15)
        if not emails_res.get("connected"):
            return {"success": False, "error": emails_res.get("error", "Email provider not connected."), "staged": 0}

        staged = 0
        for m in emails_res.get("messages", []):
            msg_id = str(m.get("id") or "")
            subject = str(m.get("subject") or "")
            snippet = str(m.get("snippet") or "")
            combined = f"{subject} {snippet}".strip()
            lower = combined.lower()
            if not any(k in lower for k in ("deadline", "due", "submit", "review", "action required", "urgent")):
                continue

            source_tag = f"email:{msg_id}"
            dup = (
                await db.execute(
                    select(InboxItem).where(InboxItem.user_id == user_id, InboxItem.source == source_tag)
                )
            ).scalar_one_or_none()
            if dup:
                continue

            ext = _deterministic_extract(f"{subject} — {snippet}", [], [])
            db.add(
                InboxItem(
                    user_id=user_id,
                    raw_content=f"[Email from {m.get('sender', 'unknown')}] {combined}"[:4000],
                    source=source_tag,
                    attachments=[{"provider": emails_res.get("provider"), "message_id": msg_id, "subject": subject}],
                    status="ready_for_review",
                    proposed_entity_type=ext.proposed_entity_type,
                    extracted_payload=ext.model_dump(),
                    processing_history=[],
                )
            )
            staged += 1

        await db.commit()
        return {"success": True, "staged": staged}
