import uuid
from datetime import datetime, timedelta, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.focus import FocusSession
from app.models.productivity import Goal, Project, Task
from app.models.user import User, UserProfile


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


async def test_phase10_weekly_review_patterns_next_week_and_phase11_context():
    alice, alice_tok = await _create_user("rev10")
    bob, bob_tok = await _create_user("rev10b")
    h_alice = {"Authorization": f"Bearer {alice_tok}"}
    h_bob = {"Authorization": f"Bearer {bob_tok}"}
    now = datetime.now(timezone.utc)

    try:
        async with AsyncSessionLocal() as db:
            proj = Project(
                user_id=alice.id,
                name="OS v5 Rollout",
                decisions=[{"decision": "Modular Monolith", "rationale": "Single transactional boundary"}],
            )
            db.add(proj)
            await db.flush()
            goal = Goal(user_id=alice.id, project_id=proj.id, title="Ship v5", progress_percent=40.0)
            db.add(goal)
            await db.flush()

            # Add 3 measured tasks exceeding estimate -> triggers underestimated_durations pattern (>=3 samples)
            for idx in range(3):
                db.add(
                    Task(
                        user_id=alice.id,
                        project_id=proj.id,
                        goal_id=goal.id,
                        title=f"Core Task {idx}",
                        status="completed",
                        completed_at=now - timedelta(hours=2),
                        estimated_minutes=30,
                        actual_minutes=60,
                    )
                )
            db.add(
                FocusSession(
                    user_id=alice.id,
                    project_id=proj.id,
                    planned_minutes=45,
                    elapsed_seconds=2700,
                    status="completed",
                    started_at=now - timedelta(hours=1),
                    ended_at=now,
                )
            )
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            rev = await client.post("/api/v1/reviews/generate", headers=h_alice)
            assert rev.status_code == 201
            rdata = rev.json()
            assert rdata["metrics_json"]["completed_tasks"] == 3
            assert rdata["metrics_json"]["focus_minutes"] == 45
            assert rdata["metrics_json"]["planned_minutes"] == 90
            assert rdata["metrics_json"]["actual_minutes"] == 180
            assert any(p["pattern"] == "underestimated_durations" for p in rdata["patterns_json"])

            # Edit reflection + apply next week plan
            upd = await client.patch(
                f"/api/v1/reviews/{rdata['id']}",
                json={"reflections": "Buffer estimates by 1.5x next sprint", "status": "reviewed"},
                headers=h_alice,
            )
            assert upd.status_code == 200
            assert "1.5x" in upd.json()["reflections"]

            applied = await client.post(f"/api/v1/reviews/{rdata['id']}/apply-next-week", headers=h_alice)
            assert applied.status_code == 200
            assert "next_week_plan" in applied.json()

            # Cross-user review isolation
            assert (
                await client.patch(f"/api/v1/reviews/{rdata['id']}", json={"reflections": "hack"}, headers=h_bob)
            ).status_code == 404

            # Phase 11 Context Builder endpoints
            p_ctx = await client.get(f"/api/v1/context/summary?scope=project&entity_id={proj.id}", headers=h_alice)
            assert p_ctx.status_code == 200
            assert p_ctx.json()["project"]["name"] == "OS v5 Rollout"
            assert p_ctx.json()["decisions"][0]["decision"] == "Modular Monolith"

            g_ctx = await client.get(f"/api/v1/context/summary?scope=goal&entity_id={goal.id}", headers=h_alice)
            assert g_ctx.status_code == 200
            assert g_ctx.json()["tasks_count"] == 3

            d_ctx = await client.get("/api/v1/context/summary?scope=daily", headers=h_alice)
            assert d_ctx.status_code == 200
            assert "work_hours" in d_ctx.json()

            # Cross-user context isolation
            assert (
                await client.get(f"/api/v1/context/summary?scope=project&entity_id={proj.id}", headers=h_bob)
            ).status_code == 404
    finally:
        await _cleanup(alice.id, bob.id)
