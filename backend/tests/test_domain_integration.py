import uuid
from datetime import date, datetime, timedelta, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.calendar import CalendarEvent
from app.models.focus import DomainEvent
from app.models.productivity import Task
from app.models.user import User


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
        await db.commit()
        await db.refresh(u)
        return u, create_access_token(str(u.id))


async def _cleanup(*user_ids):
    async with AsyncSessionLocal() as db:
        for uid in user_ids:
            await db.execute(delete(User).where(User.id == uid))
        await db.commit()


async def test_phase6_cross_domain_cascades_recurrence_and_circular_deps():
    user, token = await _create_user("dom6")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            p_res = await client.post(
                "/api/v1/projects",
                json={"name": "LifeSync Core", "role_context": "personal"},
                headers=headers,
            )
            assert p_res.status_code == 201
            project_id = p_res.json()["id"]

            g_res = await client.post(
                "/api/v1/goals",
                json={
                    "title": "Launch Core Domain",
                    "project_id": project_id,
                    "milestones": [{"title": "Schema locked"}],
                },
                headers=headers,
            )
            assert g_res.status_code == 201
            goal_id = g_res.json()["id"]

            # Create recurring task A + prerequisite task B
            t_b = await client.post(
                "/api/v1/tasks",
                json={
                    "title": "Task B",
                    "project_id": project_id,
                    "goal_id": goal_id,
                    "recurrence_rule": "daily",
                    "due_date": datetime.now(timezone.utc).isoformat(),
                    "estimated_minutes": 45,
                },
                headers=headers,
            )
            assert t_b.status_code == 201
            b_id = t_b.json()["id"]

            t_a = await client.post(
                "/api/v1/tasks",
                json={
                    "title": "Task A",
                    "project_id": project_id,
                    "goal_id": goal_id,
                    "depends_on_id": b_id,
                },
                headers=headers,
            )
            assert t_a.status_code == 201
            a_id = t_a.json()["id"]

            # Circular dependency B -> A rejected
            cyc = await client.patch(
                f"/api/v1/tasks/{b_id}",
                json={"depends_on_id": a_id},
                headers=headers,
            )
            assert cyc.status_code == 400

            # Complete recurring Task B -> creates next daily occurrence + recalculates Goal progress
            done_b = await client.patch(
                f"/api/v1/tasks/{b_id}",
                json={"status": "completed"},
                headers=headers,
            )
            assert done_b.status_code == 200

            # Re-patching completed must be idempotent for recurrence generation
            await client.patch(f"/api/v1/tasks/{b_id}", json={"status": "completed"}, headers=headers)

            # Project Workspace endpoint aggregates tasks, blockers, goals
            ws = await client.get(f"/api/v1/projects/{project_id}/workspace", headers=headers)
            assert ws.status_code == 200
            ws_data = ws.json()
            assert ws_data["project"]["name"] == "LifeSync Core"
            assert len(ws_data["goals"]) == 1
            assert ws_data["goals"][0]["progress_percent"] > 0

        async with AsyncSessionLocal() as db:
            b_count = (
                await db.execute(
                    select(func.count(Task.id)).where(Task.user_id == user.id, Task.title == "Task B")
                )
            ).scalar()
            assert b_count == 2  # Original completed + 1 recurring next day (NOT 3!)
            ev_count = (
                await db.execute(select(func.count(DomainEvent.id)).where(DomainEvent.user_id == user.id))
            ).scalar()
            assert ev_count >= 3
    finally:
        await _cleanup(user.id)


async def test_phase6_focus_session_idempotent_completion_habits_and_calendar_ics():
    user, token = await _create_user("focus6")
    other, other_tok = await _create_user("other6")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            t_res = await client.post("/api/v1/tasks", json={"title": "Deep Coding", "estimated_minutes": 60}, headers=headers)
            task_id = t_res.json()["id"]

            # Start Focus Session
            fs = await client.post(
                "/api/v1/focus/sessions",
                json={"task_id": task_id, "planned_minutes": 25},
                headers=headers,
            )
            assert fs.status_code == 201
            fs_id = fs.json()["id"]

            # Cross-user cannot update another user's focus session
            bad_patch = await client.patch(
                f"/api/v1/focus/sessions/{fs_id}",
                json={"action": "pause"},
                headers={"Authorization": f"Bearer {other_tok}"},
            )
            assert bad_patch.status_code == 404

            # Complete twice -> idempotent!
            c1 = await client.post(
                f"/api/v1/focus/sessions/{fs_id}/complete",
                json={"elapsed_seconds": 1500, "mark_task_completed": True},
                headers=headers,
            )
            assert c1.status_code == 200
            c2 = await client.post(
                f"/api/v1/focus/sessions/{fs_id}/complete",
                json={"elapsed_seconds": 1500, "mark_task_completed": True},
                headers=headers,
            )
            assert c2.status_code == 200

            # Habit rest-day streak preservation
            h_res = await client.post(
                "/api/v1/habits",
                json={"title": "Run", "frequency": "daily", "target_quantity": 5.0, "unit": "km"},
                headers=headers,
            )
            assert h_res.status_code == 201
            h_id = h_res.json()["id"]

            today = datetime.now(timezone.utc).date()
            await client.post(
                f"/api/v1/habits/{h_id}/log",
                json={"log_date": (today - timedelta(days=2)).isoformat(), "status": "completed", "quantity_value": 5.0},
                headers=headers,
            )
            await client.post(
                f"/api/v1/habits/{h_id}/log",
                json={"log_date": (today - timedelta(days=1)).isoformat(), "status": "rest", "completed": False},
                headers=headers,
            )
            h_today = await client.post(
                f"/api/v1/habits/{h_id}/log",
                json={"log_date": today.isoformat(), "status": "completed", "quantity_value": 6.0},
                headers=headers,
            )
            assert h_today.status_code == 200
            assert h_today.json()["current_streak"] == 2

            # Calendar ICS export contains focus event
            ics = await client.get("/api/v1/calendar/export.ics", headers=headers)
            assert ics.status_code == 200
            assert "BEGIN:VCALENDAR" in ics.text
            assert "Focus Session: Deep Coding" in ics.text

        async with AsyncSessionLocal() as db:
            task = (await db.execute(select(Task).where(Task.id == uuid.UUID(task_id)))).scalar_one()
            assert task.actual_minutes == 25
            assert task.status == "completed"
            cal_cnt = (
                await db.execute(
                    select(func.count(CalendarEvent.id)).where(
                        CalendarEvent.user_id == user.id, CalendarEvent.source == "focus_session"
                    )
                )
            ).scalar()
            assert cal_cnt == 1
    finally:
        await _cleanup(user.id, other.id)
