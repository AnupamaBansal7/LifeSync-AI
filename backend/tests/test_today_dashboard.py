import uuid
from datetime import date, datetime, timedelta, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.ai_system import ActionApproval, AgentRun
from app.models.calendar import CalendarEvent
from app.models.productivity import Goal, Habit, Milestone, Task
from app.models.shadow_execution import TransactionPlan
from app.models.user import User, UserPreference, UserProfile


async def _create_today_user(work_start: str = "09:00", work_end: str = "13:00"):
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"today-{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Priya Sharma",
            is_active=True,
            is_onboarded=True,
            is_email_verified=True,
        )
        db.add(user)
        await db.flush()
        db.add(
            UserProfile(
                user_id=user.id,
                work_hours_start=work_start,
                work_hours_end=work_end,
            )
        )
        db.add(UserPreference(user_id=user.id, timezone="UTC"))
        await db.commit()
        await db.refresh(user)
        token = create_access_token(str(user.id))
        return user, token


async def _cleanup_user(user_id: uuid.UUID):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()


async def test_today_dashboard_explainable_priorities_capacity_and_action_center():
    user, token = await _create_today_user(work_start="09:00", work_end="13:00")
    now = datetime.now(timezone.utc)
    today = now.date()

    try:
        async with AsyncSessionLocal() as db:
            goal = Goal(
                user_id=user.id,
                title="Ship v5 Release",
                horizon="short_term",
                role_context="personal",
                target_date=today + timedelta(days=3),
                progress_percent=25.0,
            )
            db.add(goal)
            await db.flush()
            db.add(
                Milestone(
                    goal_id=goal.id,
                    title="Security signoff",
                    target_date=today - timedelta(days=1),
                    is_completed=False,
                    order_index=0,
                )
            )

            prereq = Task(
                user_id=user.id,
                goal_id=goal.id,
                title="Write integration suite",
                priority="urgent",
                status="todo",
                role_context="personal",
                due_date=now - timedelta(days=1),
                estimated_minutes=60,
            )
            db.add(prereq)
            await db.flush()

            blocked = Task(
                user_id=user.id,
                goal_id=goal.id,
                depends_on_id=prereq.id,
                title="Deploy release candidate",
                priority="urgent",
                status="todo",
                role_context="personal",
                due_date=now + timedelta(hours=2),
                estimated_minutes=45,
            )
            db.add(blocked)

            ev_start = datetime(today.year, today.month, today.day, 10, 0, tzinfo=timezone.utc)
            db.add(
                CalendarEvent(
                    user_id=user.id,
                    title="Architecture Review",
                    event_type="meeting",
                    start_time=ev_start,
                    end_time=ev_start + timedelta(minutes=60),
                    is_locked=True,
                    role_context="personal",
                )
            )

            db.add(Habit(user_id=user.id, title="Hydrate 2L", frequency="daily", role_context="personal"))

            db.add(
                TransactionPlan(
                    user_id=user.id,
                    intent_summary="Schedule 2 study blocks",
                    status="AWAITING_APPROVAL",
                    plan_metadata={},
                )
            )
            run = AgentRun(
                user_id=user.id,
                user_query="Block 1h focus slot",
                detected_intent="calendar_scheduling",
                status="awaiting_approval",
            )
            db.add(run)
            await db.flush()
            db.add(
                ActionApproval(
                    user_id=user.id,
                    agent_run_id=run.id,
                    agent_name="CalendarAgent",
                    tool_name="schedule_event",
                    action_summary="Block 1h focus slot",
                    tool_arguments={},
                    status="pending",
                )
            )
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                "/api/v1/dashboard/summary?role_context=personal",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            data = res.json()

        assert "Priya" in data["greeting"]
        assert data["local_date_label"]
        cap = data["workload_capacity"]
        assert cap["workday_minutes"] == 240
        assert cap["scheduled_event_minutes"] == 60
        assert cap["estimated_task_minutes"] == 105
        assert cap["remaining_capacity_minutes"] == 75
        assert cap["is_overcommitted"] is False

        priorities = data["today_priorities"]
        assert len(priorities) == 2
        assert priorities[0]["title"] == "Write integration suite"
        assert priorities[0]["is_blocked"] is False
        assert any("Overdue" in r for r in priorities[0]["priority_reasons"])
        assert priorities[1]["title"] == "Deploy release candidate"
        assert priorities[1]["is_blocked"] is True

        assert any(a["kind"] == "goal_milestone" for a in data["attention_items"])
        assert len(data["action_center"]["pending_transaction_plans"]) == 1
        assert len(data["action_center"]["pending_approvals"]) == 1
        assert len(data["agent_activity"]) == 1
        assert data["daily_briefing"]["highlights"]
    finally:
        await _cleanup_user(user.id)


async def test_today_dashboard_empty_user_has_no_synthetic_activity():
    user, token = await _create_today_user(work_start="08:00", work_end="16:00")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                "/api/v1/dashboard/summary?role_context=personal",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            data = res.json()
        assert data["agent_activity"] == []
        assert data["today_priorities"] == []
        assert data["workload_capacity"]["workday_minutes"] == 480
        assert data["productivity_breakdown"]["has_data"] is False
    finally:
        await _cleanup_user(user.id)


async def test_today_dashboard_preserves_configured_gmt_and_offset_timezones():
    from app.core.timezones import resolve_user_timezone

    tz_gmt, lbl_gmt = resolve_user_timezone("GMT")
    assert lbl_gmt == "GMT"
    tz_ist, lbl_ist = resolve_user_timezone("IST")
    assert lbl_ist == "IST"
    assert tz_ist is not None
    tz_off, lbl_off = resolve_user_timezone("GMT+05:30")
    assert lbl_off == "GMT+05:30"
    assert tz_off.utcoffset(None) == timedelta(hours=5, minutes=30)

    user, token = await _create_today_user(work_start="09:00", work_end="17:00")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            upd = await client.patch(
                "/api/v1/users/preferences",
                json={"timezone": "GMT"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert upd.status_code == 200
            res = await client.get(
                "/api/v1/dashboard/summary?role_context=personal",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            assert res.json()["user_timezone"] == "GMT"
    finally:
        await _cleanup_user(user.id)
