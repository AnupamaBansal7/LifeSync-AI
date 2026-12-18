import uuid
from datetime import datetime, timedelta, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.automation import AutomationRule, AutomationTriggerLog, Notification
from app.models.calendar import DailyPlan
from app.models.productivity import Task
from app.models.user import User, UserProfile
from app.services.automation_runner import AutomationRunnerService
from app.workers.tasks import WorkerSettings, run_scheduled_automations


async def _create_auto_user():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"auto9-{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Auto User",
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


async def _cleanup(uid):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == uid))
        await db.commit()


async def test_phase9_conditions_dry_run_lease_and_idempotency():
    user, token = await _create_auto_user()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncSessionLocal() as db:
            db.add(
                Task(
                    user_id=user.id,
                    title="Overdue Urgent Deliverable",
                    priority="urgent",
                    due_date=datetime.now(timezone.utc) - timedelta(hours=3),
                    estimated_minutes=45,
                )
            )
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            create_res = await client.post(
                "/api/v1/automations",
                json={
                    "name": "Urgent Overdue Plan Builder",
                    "trigger_type": "task_overdue",
                    "conditions": {"priority": "urgent"},
                    "action_type": "generate_plan",
                    "autonomy_level": 2,
                    "requires_approval": False,
                },
                headers=headers,
            )
            assert create_res.status_code == 201
            rule_data = create_res.json()
            assert rule_data["next_run_at"] is not None
            rule_id = uuid.UUID(rule_data["id"])

            # Dry run returns preview without writing trigger log
            dry = await client.post(f"/api/v1/automations/{rule_id}/dry-run", headers=headers)
            assert dry.status_code == 200
            assert dry.json()["triggered"] is True
            assert dry.json()["dry_run"] is True

        async with AsyncSessionLocal() as db:
            log_cnt_before = (
                await db.execute(
                    select(func.count(AutomationTriggerLog.id)).where(
                        AutomationTriggerLog.automation_rule_id == rule_id
                    )
                )
            ).scalar()
            assert log_cnt_before == 0

            # Lease exclusivity
            assert await AutomationRunnerService.acquire_lease(db, rule_id, "worker-A") is True
            assert await AutomationRunnerService.acquire_lease(db, rule_id, "worker-B") is False
            await AutomationRunnerService.release_lease(db, rule_id, "worker-A")
            assert await AutomationRunnerService.acquire_lease(db, rule_id, "worker-B") is True
            await AutomationRunnerService.release_lease(db, rule_id, "worker-B")

            # Idempotency window prevents duplicate trigger logs
            from sqlalchemy.orm import selectinload
            bound_user = (
                await db.execute(
                    select(User).where(User.id == user.id).options(selectinload(User.profile), selectinload(User.preferences))
                )
            ).scalar_one()
            rule_obj = (await db.execute(select(AutomationRule).where(AutomationRule.id == rule_id))).scalar_one()
            r1 = await AutomationRunnerService.execute_rule(db, rule_obj, user=bound_user, idempotency_key="win-1")
            assert r1["triggered"] is True
            assert "daily_plan_id" in r1["output"]
            r2 = await AutomationRunnerService.execute_rule(db, rule_obj, user=bound_user, idempotency_key="win-1")
            assert r2["triggered"] is False
            assert r2["deduplicated"] is True

            plan_cnt = (await db.execute(select(func.count(DailyPlan.id)).where(DailyPlan.user_id == user.id))).scalar()
            assert plan_cnt == 1

            # Verify WorkerSettings cron functions
            assert run_scheduled_automations in WorkerSettings.functions
            assert len(WorkerSettings.cron_jobs) >= 3
    finally:
        await _cleanup(user.id)
