import uuid
from datetime import date, datetime, timedelta, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.calendar import CalendarEvent
from app.models.productivity import Task
from app.models.user import User, UserPreference, UserProfile


async def _create_planner_user():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"plan8-{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Planner User",
            is_active=True,
            is_onboarded=True,
            is_email_verified=True,
        )
        db.add(u)
        await db.flush()
        db.add(UserProfile(user_id=u.id, work_hours_start="09:00", work_hours_end="13:00"))
        db.add(UserPreference(user_id=u.id, timezone="UTC"))
        await db.commit()
        await db.refresh(u)
        return u, create_access_token(str(u.id))


async def _cleanup(uid):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == uid))
        await db.commit()


async def test_planner_preserves_locked_events_dependencies_and_infeasible_deadlines():
    user, token = await _create_planner_user()
    headers = {"Authorization": f"Bearer {token}"}
    target_day = date.today() + timedelta(days=2)  # Future day -> full 09:00..13:00 window available

    try:
        async with AsyncSessionLocal() as db:
            # Lock 09:30 - 11:00
            ev = CalendarEvent(
                user_id=user.id,
                title="Locked Sync",
                event_type="meeting",
                start_time=datetime(target_day.year, target_day.month, target_day.day, 9, 30, tzinfo=timezone.utc),
                end_time=datetime(target_day.year, target_day.month, target_day.day, 11, 0, tzinfo=timezone.utc),
                is_locked=True,
                source="local",
            )
            db.add(ev)

            # Dependency chain: T1 (30m) -> T2 (60m); plus Impossible task needing 180m due by 12:30
            t1 = Task(user_id=user.id, title="Step 1 Design", priority="high", estimated_minutes=30)
            db.add(t1)
            await db.flush()

            t2 = Task(
                user_id=user.id,
                title="Step 2 Implement",
                priority="urgent",
                estimated_minutes=60,
                depends_on_id=t1.id,
            )
            t_imp = Task(
                user_id=user.id,
                title="Massive Audit",
                priority="high",
                estimated_minutes=180,
                due_date=datetime(target_day.year, target_day.month, target_day.day, 12, 30, tzinfo=timezone.utc),
            )
            db.add_all([t2, t_imp])
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            gen = await client.post(
                "/api/v1/planner/generate",
                json={"plan_date": target_day.isoformat(), "horizon_days": 1, "break_minutes": 10},
                headers=headers,
            )
            assert gen.status_code == 200
            data = gen.json()

            blocks = {b["title"]: b for b in data["scheduled_blocks"]}
            assert "Step 1 Design" in blocks
            assert "Step 2 Implement" in blocks
            # Step 2 must start strictly after Step 1 ends
            s1_end = datetime.fromisoformat(blocks["Step 1 Design"]["end_time"])
            s2_start = datetime.fromisoformat(blocks["Step 2 Implement"]["start_time"])
            assert s2_start >= s1_end

            # Locked 09:30..11:00 must never be overlapped
            locked_s = datetime(target_day.year, target_day.month, target_day.day, 9, 30, tzinfo=timezone.utc)
            locked_e = datetime(target_day.year, target_day.month, target_day.day, 11, 0, tzinfo=timezone.utc)
            for b in data["scheduled_blocks"]:
                bs = datetime.fromisoformat(b["start_time"])
                be = datetime.fromisoformat(b["end_time"])
                assert not (bs < locked_e and be > locked_s)

            # Massive Audit cannot fit -> explicitly flagged as infeasible deadline
            assert any(i["title"] == "Massive Audit" for i in data["infeasible_deadlines"])

            # Apply plan twice -> idempotent calendar creation
            plan_id = data["plan_id"]
            ap1 = await client.post(f"/api/v1/planner/{plan_id}/apply", headers=headers)
            assert ap1.status_code == 200
            assert ap1.json()["created_events"] == len(data["scheduled_blocks"])

            ap2 = await client.post(f"/api/v1/planner/{plan_id}/apply", headers=headers)
            assert ap2.status_code == 200
            assert ap2.json()["created_events"] == 0

            # Adaptive replan runs cleanly
            rep = await client.post(
                "/api/v1/planner/replan",
                json={"target_date": target_day.isoformat()},
                headers=headers,
            )
            assert rep.status_code == 200

        async with AsyncSessionLocal() as db:
            ai_events = (
                await db.execute(
                    select(func.count(CalendarEvent.id)).where(
                        CalendarEvent.user_id == user.id, CalendarEvent.source == "ai_suggested"
                    )
                )
            ).scalar()
            assert ai_events == len(data["scheduled_blocks"])
    finally:
        await _cleanup(user.id)
