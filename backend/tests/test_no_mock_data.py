import asyncio
from datetime import datetime, timedelta, timezone
import uuid
from unittest.mock import patch

import httpx
from sqlalchemy import delete

from app.ai.embeddings import generate_embedding_with_status
from app.ai.memory.rag_service import retrieve_context_for_query
from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.db.session import AsyncSessionLocal
from app.main import app
from app.models.automation import AutomationRule
from app.models.productivity import Task
from app.models.user import User
from app.services.automation_runner import AutomationRunnerService
from app.services.integrations_service import IntegrationsService


def test_embeddings_report_unavailable_without_fake_hash_vectors():
    async def _run():
        with patch.object(settings, "OPENAI_API_KEY", ""), patch.object(settings, "DEFAULT_AI_PROVIDER", "openai_compatible"):
            res = await generate_embedding_with_status("hello world architecture test")
            assert res.available is False
            assert res.vector is None
            assert res.provider == "none"

    asyncio.run(_run())


async def test_no_mock_emails_and_real_habit_history_and_automation_conditions():
    await rate_limiter.reset()
    email = f"nomock_{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongPassword!123"
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        reg = await client.post("/api/v1/auth/register", json={"email": email, "password": password, "full_name": "Real Data User"})
        assert reg.status_code == 201
        uid = uuid.UUID(reg.json()["user"]["id"])
        headers = {"Authorization": f"Bearer {reg.json()['tokens']['access_token']}"}

        # 1. Email returns disconnected empty list (never Alex Mercer mock messages)
        email_res = await client.get("/api/v1/email/messages", headers=headers)
        assert email_res.status_code == 200
        ej = email_res.json()
        assert ej["connected"] is False
        assert ej["provider"] == "none"
        assert ej["messages"] == []

        intel_res = await client.get("/api/v1/email/intelligence-summary", headers=headers)
        assert intel_res.status_code == 200
        assert intel_res.json()["connected"] is False
        assert intel_res.json()["extracted_deadlines"] == []

        # 2. Dashboard returns honest 0 score with breakdown & 0 emails on fresh account
        dash = await client.get("/api/v1/dashboard/summary?role_context=personal", headers=headers)
        assert dash.status_code == 200
        dj = dash.json()
        assert dj["productivity_score"] == 0
        assert dj["productivity_breakdown"]["has_data"] is False
        assert dj["metrics"]["unread_emails_count"] == 0

        # 3. Real Habit history reflects logged check-ins
        h_res = await client.post("/api/v1/habits", json={"title": "Deep Reading", "frequency": "daily"}, headers=headers)
        assert h_res.status_code == 201
        habit_id = h_res.json()["id"]
        assert h_res.json()["completed_today"] is False
        assert len(h_res.json()["recent_history"]) == 7
        assert h_res.json()["recent_history"][-1]["completed"] is False

        log_res = await client.post(f"/api/v1/habits/{habit_id}/log", json={"completed": True}, headers=headers)
        assert log_res.status_code == 200
        assert log_res.json()["completed_today"] is True
        assert log_res.json()["current_streak"] == 1
        assert log_res.json()["recent_history"][-1]["completed"] is True

        # 4. Projects API accepts role_context=all, structured notes, and computes progress_percent
        proj = await client.post("/api/v1/projects", json={"name": "Real Project"}, headers=headers)
        assert proj.status_code == 201
        proj_id = proj.json()["id"]

        note_res = await client.post(f"/api/v1/projects/{proj_id}/notes", json={"note": "Real persisted note"}, headers=headers)
        assert note_res.status_code == 200
        assert len(note_res.json()["notes"]) == 1
        assert note_res.json()["notes"][0]["content"] == "Real persisted note"

        plist = await client.get("/api/v1/projects?role_context=all", headers=headers)
        assert plist.status_code == 200
        assert any(p["id"] == proj_id for p in plist.json())

        # 5. RAG keyword fallback works honestly when embeddings unavailable
        mem = await client.post("/api/v1/memory", json={"content": "Prefer deep work at 9 AM UTC", "category": "preference"}, headers=headers)
        assert mem.status_code == 201
        async with AsyncSessionLocal() as db:
            ctx_items = await retrieve_context_for_query(db, uid, "deep work 9 AM")
            assert any("Prefer deep work" in item["content"] for item in ctx_items)
            assert all(item["retrieval_mode"] == "keyword_fallback" for item in ctx_items)

        # 6. Automation conditions do NOT falsely fire when deadlines do not exist
        async with AsyncSessionLocal() as db:
            rule = AutomationRule(
                user_id=uid,
                name="Deadline Watch",
                trigger_type="deadline_approaching",
                trigger_config={"hours_before": 24},
                action_type="notify",
                action_config={},
                is_active=True,
            )
            db.add(rule)
            await db.commit()
            eval_res = await AutomationRunnerService.evaluate_user_automations(db, uid)
            assert eval_res == []  # No tasks approaching deadline -> must NOT trigger

            # Add a task due in 2 hours -> NOW it triggers honestly
            db.add(Task(
                user_id=uid,
                title="Submit Compliance Doc",
                due_date=datetime.now(timezone.utc) + timedelta(hours=2),
                status="todo",
            ))
            await db.commit()
            eval_res2 = await AutomationRunnerService.evaluate_user_automations(db, uid)
            assert len(eval_res2) == 1
            assert eval_res2[0]["triggered"] is True

        # Cleanup
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.email == email))
            await db.commit()
