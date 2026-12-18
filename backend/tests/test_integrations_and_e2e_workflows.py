import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.calendar import CalendarEvent
from app.models.inbox import InboxItem
from app.models.productivity import Goal, Project, Task
from app.models.user import User, UserProfile
from app.services.integrations_service import IntegrationsService


async def _create_user(prefix: str):
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"{prefix}-{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name=prefix.capitalize(),
            is_active=True,
            is_onboarded=True,
            is_email_verified=True,
        )
        db.add(u)
        await db.flush()
        db.add(UserProfile(user_id=u.id, work_hours_start="09:00", work_hours_end="17:00"))
        await db.commit()
        await db.refresh(u)
        return u, create_access_token(str(u.id))


async def _cleanup(*user_ids):
    async with AsyncSessionLocal() as db:
        for uid in user_ids:
            await db.execute(delete(User).where(User.id == uid))
        await db.commit()


async def test_phase12_gcal_dedup_gmail_inbox_extraction_and_drive_import():
    alice, alice_tok = await _create_user("int12a")
    bob, bob_tok = await _create_user("int12b")
    h_alice = {"Authorization": f"Bearer {alice_tok}"}

    sample_events = {
        "connected": True,
        "events": [
            {
                "id": "gcal-evt-101",
                "summary": "External Board Review",
                "start": {"dateTime": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()},
                "end": {"dateTime": (datetime.now(timezone.utc) + timedelta(days=1, hours=1)).isoformat()},
            }
        ],
    }
    sample_emails = {
        "connected": True,
        "provider": "google",
        "unread_count": 1,
        "important_count": 1,
        "messages": [
            {
                "id": "gmail-msg-99",
                "sender": "pm@example.com",
                "subject": "Deadline: Submit API audit before Friday",
                "snippet": "Please submit the API audit report and spend two hours reviewing it.",
                "is_read": False,
                "is_starred": True,
            }
        ],
    }

    try:
        async with AsyncSessionLocal() as db:
            with patch.object(
                IntegrationsService, "list_google_calendar_events", new=AsyncMock(return_value=sample_events)
            ):
                s1 = await IntegrationsService.sync_google_calendar_to_db(db, alice.id)
                assert s1["inserted"] == 1
                # Re-sync must deduplicate (0 inserted)
                s2 = await IntegrationsService.sync_google_calendar_to_db(db, alice.id)
                assert s2["inserted"] == 0

            with patch.object(
                IntegrationsService, "fetch_unified_emails", new=AsyncMock(return_value=sample_emails)
            ):
                e1 = await IntegrationsService.extract_gmail_commitments_to_inbox(db, alice.id)
                assert e1["staged"] == 1
                e2 = await IntegrationsService.extract_gmail_commitments_to_inbox(db, alice.id)
                assert e2["staged"] == 0

            cal_cnt = (
                await db.execute(
                    select(func.count(CalendarEvent.id)).where(
                        CalendarEvent.user_id == alice.id, CalendarEvent.external_event_id == "gcal-evt-101"
                    )
                )
            ).scalar()
            assert cal_cnt == 1

            inbox_cnt = (
                await db.execute(
                    select(func.count(InboxItem.id)).where(
                        InboxItem.user_id == alice.id, InboxItem.source == "email:gmail-msg-99"
                    )
                )
            ).scalar()
            assert inbox_cnt == 1

        # Drive import endpoint respects FK project ownership
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bob_proj = (
                await client.post(
                    "/api/v1/projects", json={"name": "Bob Private"}, headers={"Authorization": f"Bearer {bob_tok}"}
                )
            ).json()
            bad_drive = await client.post(
                "/api/v1/integrations/google/drive/import",
                json={"title": "Doc", "content": "Cross tenant import attempt text", "project_id": bob_proj["id"]},
                headers=h_alice,
            )
            assert bad_drive.status_code in (403, 404)

            alice_proj = (
                await client.post("/api/v1/projects", json={"name": "Alice Docs"}, headers=h_alice)
            ).json()
            ok_drive = await client.post(
                "/api/v1/integrations/google/drive/import",
                json={
                    "title": "Architecture Design Notes",
                    "content": "Monolithic modular service architecture using PostgreSQL and ARQ workers.",
                    "project_id": alice_proj["id"],
                    "external_file_id": "drive-file-42",
                },
                headers=h_alice,
            )
            assert ok_drive.status_code == 200
            assert ok_drive.json()["imported_chunks"] >= 1
    finally:
        await _cleanup(alice.id, bob.id)


async def test_phase14_end_to_end_inbox_focus_planner_review_workflow():
    user, token = await _create_user("e2e14")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Create Project + Goal
            proj = (
                await client.post("/api/v1/projects", json={"name": "E2E Launch"}, headers=headers)
            ).json()
            goal = (
                await client.post(
                    "/api/v1/goals",
                    json={"title": "Ship E2E Milestone", "project_id": proj["id"]},
                    headers=headers,
                )
            ).json()

            # 2. Capture NL item in Universal Inbox -> Convert to Task linked to Project & Goal
            cap = (
                await client.post(
                    "/api/v1/inbox",
                    json={"raw_content": "Prepare security checklist tomorrow and spend 1 hour verifying it"},
                    headers=headers,
                )
            ).json()
            conv = (
                await client.post(
                    f"/api/v1/inbox/{cap['id']}/convert",
                    json={"entity_type": "task", "project_id": proj["id"], "goal_id": goal["id"]},
                    headers=headers,
                )
            ).json()
            task_id = conv["entity_id"]

            # 3. Planner generates plan for tomorrow containing converted task & applies to calendar
            tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
            plan = (
                await client.post(
                    "/api/v1/planner/generate",
                    json={"plan_date": tomorrow, "horizon_days": 1},
                    headers=headers,
                )
            ).json()
            assert any(b["task_id"] == task_id for b in plan["scheduled_blocks"])
            applied = await client.post(f"/api/v1/planner/{plan['plan_id']}/apply", headers=headers)
            assert applied.status_code == 200

            # 4. Run Focus Session -> complete & mark task completed
            fs = (
                await client.post(
                    "/api/v1/focus/sessions",
                    json={"task_id": task_id, "planned_minutes": 45},
                    headers=headers,
                )
            ).json()
            await client.post(
                f"/api/v1/focus/sessions/{fs['id']}/complete",
                json={"elapsed_seconds": 2700, "mark_task_completed": True},
                headers=headers,
            )

            # 5. Goal progress automatically rolled up to 100%, Weekly Review captures completed task & focus minutes
            g_list = (await client.get("/api/v1/goals", headers=headers)).json()
            assert g_list[0]["progress_percent"] == 100.0

            rev = (await client.post("/api/v1/reviews/generate", headers=headers)).json()
            assert rev["metrics_json"]["completed_tasks"] >= 1
            assert rev["metrics_json"]["focus_minutes"] >= 45
    finally:
        await _cleanup(user.id)


async def test_github_notion_and_microsoft_real_integrations():
    from unittest.mock import MagicMock
    from app.core.security import encrypt_secret
    from app.models.ai_system import KnowledgeDocument
    from app.models.user import UserIntegration

    user, tok = await _create_user("multiint")
    headers = {"Authorization": f"Bearer {tok}"}

    def _mock_response(status_code: int, json_body, headers_map=None):
        resp = MagicMock()
        resp.status_code = status_code
        resp.json.return_value = json_body
        resp.headers = headers_map or {}
        resp.text = str(json_body)
        return resp

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Invalid GitHub token is rejected (400)
            bad_gh = MagicMock()
            bad_gh.__aenter__ = AsyncMock(return_value=bad_gh)
            bad_gh.__aexit__ = AsyncMock(return_value=False)
            bad_gh.get = AsyncMock(return_value=_mock_response(401, {"message": "Bad credentials"}))
            with patch("app.services.integrations_service.httpx.AsyncClient", return_value=bad_gh):
                r_bad = await client.post(
                    "/api/v1/integrations/github/connect-token",
                    json={"token": "ghp_invalid_token_123456"},
                    headers=headers,
                )
                assert r_bad.status_code == 400

            # 2. Valid GitHub PAT connects, verifies, and deduplicates issue sync into Tasks
            gh_client = MagicMock()
            gh_client.__aenter__ = AsyncMock(return_value=gh_client)
            gh_client.__aexit__ = AsyncMock(return_value=False)

            async def _gh_get(url, **kwargs):
                if url.endswith("/user"):
                    return _mock_response(200, {"login": "octocat", "email": "octo@github.com"}, {"X-OAuth-Scopes": "read:user, repo"})
                if url.endswith("/issues"):
                    return _mock_response(
                        200,
                        [
                            {
                                "number": 42,
                                "title": "Fix OAuth refresh concurrency bug",
                                "html_url": "https://github.com/org/repo/issues/42",
                                "body": "Resolve token refresh race.",
                                "labels": [{"name": "bug"}],
                                "repository": {"full_name": "org/lifesync"},
                            }
                        ],
                    )
                return _mock_response(404, {})

            gh_client.get = _gh_get
            with patch("app.services.integrations_service.httpx.AsyncClient", return_value=gh_client):
                c_gh = await client.post(
                    "/api/v1/integrations/github/connect-token",
                    json={"token": "ghp_real_valid_pat_token_123456"},
                    headers=headers,
                )
                assert c_gh.status_code == 200
                assert c_gh.json()["login"] == "octocat"

                v_gh = await client.post("/api/v1/integrations/github/verify", headers=headers)
                assert v_gh.status_code == 200 and v_gh.json()["connected"] is True

                s1 = await client.post("/api/v1/integrations/github/sync", headers=headers)
                assert s1.status_code == 200
                assert s1.json()["summary"]["inserted"] == 1

                s2 = await client.post("/api/v1/integrations/github/sync", headers=headers)
                assert s2.status_code == 200
                assert s2.json()["summary"]["inserted"] == 0

            # 3. Notion secret verifies & syncs workspace pages into KnowledgeDocument RAG
            nt_client = MagicMock()
            nt_client.__aenter__ = AsyncMock(return_value=nt_client)
            nt_client.__aexit__ = AsyncMock(return_value=False)

            async def _nt_get(url, **kwargs):
                if url.endswith("/users/me"):
                    return _mock_response(200, {"name": "LifeSync Bot", "bot": {"workspace_name": "Engineering HQ"}})
                if "/blocks/" in url:
                    return _mock_response(
                        200,
                        {"results": [{"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "PostgreSQL + ARQ production checklist."}]}}]},
                    )
                return _mock_response(404, {})

            async def _nt_post(url, **kwargs):
                if url.endswith("/search"):
                    return _mock_response(
                        200,
                        {
                            "results": [
                                {
                                    "id": "page-abc-123",
                                    "url": "https://notion.so/page-abc-123",
                                    "properties": {"Name": {"type": "title", "title": [{"plain_text": "Architecture Runbook"}]}},
                                }
                            ]
                        },
                    )
                return _mock_response(404, {})

            nt_client.get = _nt_get
            nt_client.post = _nt_post
            with patch("app.services.integrations_service.httpx.AsyncClient", return_value=nt_client):
                c_nt = await client.post(
                    "/api/v1/integrations/notion/connect-token",
                    json={"token": "ntn_valid_secret_token_987654"},
                    headers=headers,
                )
                assert c_nt.status_code == 200

                s_nt = await client.post("/api/v1/integrations/notion/sync", headers=headers)
                assert s_nt.status_code == 200
                assert s_nt.json()["summary"]["pages_synced"] == 1
                assert s_nt.json()["summary"]["chunks_ingested"] >= 1

            # 4. Microsoft Outlook Calendar sync deduplicates Graph /me/events
            async with AsyncSessionLocal() as db:
                db.add(
                    UserIntegration(
                        user_id=user.id,
                        service="microsoft",
                        status="connected",
                        account_email="user@outlook.com",
                        access_token=encrypt_secret("real-graph-access-token"),
                        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                    )
                )
                await db.commit()

            start_ev = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0)
            ms_client = MagicMock()
            ms_client.__aenter__ = AsyncMock(return_value=ms_client)
            ms_client.__aexit__ = AsyncMock(return_value=False)
            ms_client.get = AsyncMock(
                return_value=_mock_response(
                    200,
                    {
                        "value": [
                            {
                                "id": "ms-evt-555",
                                "subject": "Outlook Quarterly Planning",
                                "start": {"dateTime": start_ev.isoformat()},
                                "end": {"dateTime": (start_ev + timedelta(hours=1)).isoformat()},
                            }
                        ]
                    },
                )
            )
            with patch("app.services.integrations_service.httpx.AsyncClient", return_value=ms_client):
                ms1 = await client.post("/api/v1/integrations/microsoft/sync", headers=headers)
                assert ms1.status_code == 200
                assert ms1.json()["summary"]["calendar"]["inserted"] == 1

                ms2 = await client.post("/api/v1/integrations/microsoft/sync", headers=headers)
                assert ms2.status_code == 200
                assert ms2.json()["summary"]["calendar"]["inserted"] == 0

            async with AsyncSessionLocal() as db:
                gh_tasks = (await db.execute(select(Task).where(Task.user_id == user.id, Task.created_by_agent == "GitHubSync"))).scalars().all()
                nt_docs = (await db.execute(select(KnowledgeDocument).where(KnowledgeDocument.user_id == user.id))).scalars().all()
                ms_evts = (await db.execute(select(CalendarEvent).where(CalendarEvent.user_id == user.id, CalendarEvent.source == "microsoft_calendar"))).scalars().all()
                assert len(gh_tasks) == 1
                assert len(nt_docs) >= 1
                assert len(ms_evts) == 1
    finally:
        await _cleanup(user.id)


async def test_llm_conversational_reply_and_gmail_app_password_flows():
    from unittest.mock import MagicMock
    from app.ai.orchestrator import run_multi_agent_pipeline
    from app.ai.providers.ollama_local import OllamaLocalProvider
    from app.ai.providers.registry import ProviderRegistry, SmartRoutingAIProvider
    from app.core.config import settings

    user, tok = await _create_user("aigmail")
    headers = {"Authorization": f"Bearer {tok}"}

    try:
        # 1. Verify ProviderRegistry falls back to Ollama when cloud key is placeholder
        with patch.object(settings, "DEFAULT_AI_PROVIDER", "openai_compatible"), patch.object(
            settings, "OPENAI_API_KEY", "sk-your-key-placeholder"
        ):
            ProviderRegistry.reset_cache()
            prov = ProviderRegistry.get_provider()
            assert isinstance(prov, SmartRoutingAIProvider)
            assert prov.provider_name == "ollama_local"

        # 2. Verify OllamaLocalProvider auto-discovers pulled model (e.g. llama3.2:1b) when configured model missing
        ol = OllamaLocalProvider(chat_model="llama3.1:8b")
        tags_resp = MagicMock()
        tags_resp.status_code = 200
        tags_resp.json.return_value = {"models": [{"name": "llama3.2:1b"}]}
        ol_client = MagicMock()
        ol_client.__aenter__ = AsyncMock(return_value=ol_client)
        ol_client.__aexit__ = AsyncMock(return_value=False)
        ol_client.get = AsyncMock(return_value=tags_resp)
        with patch("app.ai.providers.ollama_local.httpx.AsyncClient", return_value=ol_client):
            resolved = await ol.resolve_chat_model()
            assert resolved == "llama3.2:1b"

        # 3. Verify orchestrator uses direct contextual LLM content when no tool calls returned (instead of fixed boilerplate)
        fake_provider = MagicMock()
        fake_provider.provider_name = "ollama_local"
        fake_provider.chat_complete_with_tools = AsyncMock(
            return_value={
                "content": "Focus on your highest-leverage deliverable first, then take a 10-minute reset walk.",
                "tool_calls": [],
            }
        )
        fake_provider.generate_embedding = AsyncMock(return_value=None)
        async with AsyncSessionLocal() as db:
            with patch("app.ai.providers.ProviderRegistry.get_provider", return_value=fake_provider):
                _conv, run, _steps, _approvals = await run_multi_agent_pipeline(
                    db=db,
                    user=user,
                    user_message="How should I structure my deep work session today?",
                    active_role="personal",
                )
                assert "highest-leverage deliverable" in run.final_response
                assert getattr(run, "spoken_reply", None)

        # 4. Verify Gmail App Password IMAP/SMTP connect + Calendar .ics sync + OAuth runtime config
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            fake_imap = MagicMock()
            fake_imap.login = MagicMock(return_value=("OK", [b"Logged in"]))
            fake_imap.select = MagicMock(return_value=("OK", [b"1"]))
            fake_imap.search = MagicMock(return_value=("OK", [b"1"]))
            raw_rfc822 = (
                b"From: mentor@university.edu\r\n"
                b"To: student@gmail.com\r\n"
                b"Subject: Capstone Feedback Ready\r\n"
                b"Date: Thu, 17 Dec 2026 18:00:00 +0000\r\n"
                b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
                b"Please submit the final report before Friday."
            )
            fake_imap.fetch = MagicMock(return_value=("OK", [(b"1 (FLAGS (\\Unseen))", raw_rfc822)]))
            fake_imap.logout = MagicMock(return_value=("BYE", [b"Logging out"]))

            ics_body = (
                "BEGIN:VCALENDAR\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:ics-evt-900\r\n"
                "SUMMARY:Live iCal Seminar\r\n"
                "DTSTART:20261220T100000Z\r\n"
                "DTEND:20261220T113000Z\r\n"
                "END:VEVENT\r\n"
                "END:VCALENDAR\r\n"
            )
            ics_resp = MagicMock()
            ics_resp.status_code = 200
            ics_resp.text = ics_body
            ics_client = MagicMock()
            ics_client.__aenter__ = AsyncMock(return_value=ics_client)
            ics_client.__aexit__ = AsyncMock(return_value=False)
            ics_client.get = AsyncMock(return_value=ics_resp)

            fake_smtp = MagicMock()
            fake_smtp.__enter__ = MagicMock(return_value=fake_smtp)
            fake_smtp.__exit__ = MagicMock(return_value=False)

            with patch("app.services.integrations_service.imaplib.IMAP4_SSL", return_value=fake_imap), patch(
                "app.services.integrations_service._is_safe_https_feed_url", return_value=True
            ), patch("app.services.integrations_service.httpx.AsyncClient", return_value=ics_client), patch(
                "app.services.integrations_service.smtplib.SMTP_SSL", return_value=fake_smtp
            ):
                r_conn = await client.post(
                    "/api/v1/integrations/google/connect-app-password",
                    json={
                        "email": "student@gmail.com",
                        "app_password": "abcd efgh ijkl mnop",
                        "calendar_ics_url": "https://calendar.google.com/calendar/ical/example/basic.ics",
                    },
                    headers=headers,
                )
                assert r_conn.status_code == 200
                assert r_conn.json()["mode"] == "app_password"

                r_mail = await client.get("/api/v1/email/messages", headers=headers)
                assert r_mail.status_code == 200
                assert r_mail.json()["connected"] is True
                assert r_mail.json()["messages"][0]["subject"] == "Capstone Feedback Ready"

                r_send = await client.post(
                    "/api/v1/email/send",
                    json={"to": "mentor@university.edu", "subject": "Re: Feedback", "body": "Thank you!"},
                    headers=headers,
                )
                assert r_send.status_code == 200
                assert r_send.json()["success"] is True

                r_sync = await client.post("/api/v1/integrations/google/sync", headers=headers)
                assert r_sync.status_code == 200
                assert r_sync.json()["summary"]["calendar"]["inserted"] == 1
    finally:
        ProviderRegistry.reset_cache()
        await _cleanup(user.id)
