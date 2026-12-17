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
