from datetime import datetime, timedelta, timezone
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select

from app.ai.orchestrator import execute_approved_tool
from app.ai.tools import get_tool
from app.ai.tools.computer_use_tools import (
    InspectWindowStateTool,
    OpenApplicationTool,
    SendKeyboardInputTool,
    SimulateMouseActionTool,
)
from app.ai.tools.goal_tools import CreateGoalTool
from app.api.v1 import projects as projects_router
from app.core.config import Settings, settings
from app.core.security import encrypt_secret
from app.db.session import AsyncSessionLocal
from app.models.calendar import CalendarEvent
from app.models.productivity import Goal, Milestone, Task
from app.models.user import User, UserIntegration
from app.models.workflow import WorkflowExecution, WorkflowStepExecution
from app.services.integrations_service import IntegrationsService
from app.services.supervisor_agent import AgentContext, SupervisorAgent
from app.services.workflow_engine import WorkflowEngineService


async def _create_test_user(db, prefix: str = "audit") -> User:
    u = User(
        email=f"{prefix}-{uuid.uuid4().hex[:8]}@lifesync.test",
        full_name="Audit Test User",
        hashed_password="hashed-password-placeholder",
        is_active=True,
        is_onboarded=True,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


def test_projects_router_has_no_duplicate_routes():
    seen = []
    for route in projects_router.router.routes:
        methods = tuple(sorted(getattr(route, "methods", []) or []))
        seen.append((route.path, methods))
    assert len(seen) == len(set(seen)), f"Duplicate routes detected: {seen}"
    workspace_routes = [r for r in seen if r[0].endswith("/workspace")]
    assert len(workspace_routes) == 1


def test_production_security_rejects_missing_encryption_key_and_default_db_password():
    missing_enc = Settings(
        APP_ENV="production",
        DEBUG=False,
        SECRET_KEY="a" * 64,
        INTEGRATION_ENCRYPTION_KEY="",
        DATABASE_URL="postgresql+asyncpg://produser:StrongPass99@postgres:5432/lifesync",
        ALLOW_DEV_MOCKS=False,
        ALLOWED_ORIGINS=["https://app.lifesync.example"],
    )
    with pytest.raises(RuntimeError, match="INTEGRATION_ENCRYPTION_KEY"):
        missing_enc.validate_production_security()

    default_db = Settings(
        APP_ENV="production",
        DEBUG=False,
        SECRET_KEY="a" * 64,
        INTEGRATION_ENCRYPTION_KEY="k" * 32,
        DATABASE_URL="postgresql+asyncpg://lifesync:lifesync_secret@postgres:5432/lifesync_db",
        ALLOW_DEV_MOCKS=False,
        ALLOWED_ORIGINS=["https://app.lifesync.example"],
    )
    with pytest.raises(RuntimeError, match="lifesync_secret"):
        default_db.validate_production_security()


@pytest.mark.asyncio
async def test_mock_tokens_are_rejected_across_integrations_when_dev_mocks_disabled():
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db, "mock-gate")
        try:
            db.add(
                UserIntegration(
                    user_id=user.id,
                    service="google",
                    status="connected",
                    account_email="mock@test.local",
                    access_token=encrypt_secret("mock-token-123456"),
                )
            )
            db.add(
                UserIntegration(
                    user_id=user.id,
                    service="microsoft",
                    status="connected",
                    account_email="mock@outlook.com",
                    access_token=encrypt_secret("mock-ms-token-123456"),
                )
            )
            await db.commit()

            with patch.object(settings, "ALLOW_DEV_MOCKS", False):
                assert await IntegrationsService.get_valid_google_token(db, user.id) is None
                assert await IntegrationsService.get_valid_microsoft_token(db, user.id) is None
                drive_res = await IntegrationsService.search_drive_files(db, user.id, "Sprint")
                assert drive_res["success"] is False
                doc_res = await IntegrationsService.create_google_doc(db, user.id, "Test Doc")
                assert doc_res["success"] is False
                sheet_res = await IntegrationsService.create_google_sheet(db, user.id, "Test Sheet", ["A"])
                assert sheet_res["success"] is False
                tasks_res = await IntegrationsService.sync_google_tasks_with_db(db, user.id)
                assert tasks_res["success"] is False
                email_extract = await IntegrationsService.extract_tasks_from_email_content(db, user.id, "msg-001")
                assert email_extract["success"] is False
        finally:
            await db.execute(delete(Task).where(Task.user_id == user.id))
            await db.execute(delete(UserIntegration).where(UserIntegration.user_id == user.id))
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()


@pytest.mark.asyncio
async def test_sync_google_calendar_to_db_handles_normalized_string_timestamps():
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db, "gcal-sync")
        start_dt = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0)
        end_dt = start_dt + timedelta(hours=1)
        try:
            mock_events = {
                "success": True,
                "count": 1,
                "events": [
                    {
                        "id": "gcal-evt-unique-1",
                        "title": "Architecture Review",
                        "start": start_dt.isoformat(),
                        "end": end_dt.isoformat(),
                    }
                ],
            }
            with patch.object(
                IntegrationsService,
                "list_google_calendar_events",
                new=AsyncMock(return_value=mock_events),
            ):
                res1 = await IntegrationsService.sync_google_calendar_to_db(db, user.id)
                assert res1["success"] is True
                assert res1["inserted"] == 1

                # Idempotent re-sync must not insert duplicates
                res2 = await IntegrationsService.sync_google_calendar_to_db(db, user.id)
                assert res2["success"] is True
                assert res2["inserted"] == 0

            stored = (
                await db.execute(select(CalendarEvent).where(CalendarEvent.user_id == user.id))
            ).scalars().all()
            assert len(stored) == 1
            assert stored[0].title == "Architecture Review"
            assert stored[0].external_event_id == "gcal-evt-unique-1"
        finally:
            await db.execute(delete(CalendarEvent).where(CalendarEvent.user_id == user.id))
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()


@pytest.mark.asyncio
async def test_supervisor_daily_plan_and_disconnected_google_doc_honesty():
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db, "supervisor")
        try:
            ctx = AgentContext(user_id=user.id, user_name=user.full_name, active_role="personal")
            plan_out = await SupervisorAgent._execute_daily_plan_agent(db, ctx, "plan my day")
            assert plan_out["status"] == "completed"
            assert plan_out["mode"] == "DIRECT_EXECUTION"

            doc_out = await SupervisorAgent._execute_document_agent(db, ctx, "create a google doc for Q4 plan")
            assert doc_out["status"] == "failed"
            assert "unavailable" in doc_out["display_reply"].lower()
            assert "docs.google.com/document/d/" not in doc_out["display_reply"]
        finally:
            await db.execute(delete(Task).where(Task.user_id == user.id))
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()


@pytest.mark.asyncio
async def test_computer_use_and_workflow_policy_and_goal_ownership():
    async with AsyncSessionLocal() as db:
        owner = await _create_test_user(db, "owner")
        attacker = await _create_test_user(db, "attacker")
        try:
            with patch.object(settings, "COMPUTER_USE_LOCAL_AGENT_ENABLED", False):
                for tool_inst, args in [
                    (OpenApplicationTool(), {"app_name": "calculator"}),
                    (InspectWindowStateTool(), {}),
                    (SendKeyboardInputTool(), {"text": "hello"}),
                    (SimulateMouseActionTool(), {"action": "click", "x": 10, "y": 10}),
                ]:
                    res = await tool_inst.execute(db, owner.id, args)
                    assert res["status"] == "blocked"
                    assert res.get("verified") is False

                # Even inside workflow engine, policy blocks computer-use tool
                wf = await WorkflowEngineService.create_workflow(
                    db=db,
                    user_id=owner.id,
                    name="Disallowed Computer Use Workflow",
                    steps_plan=[
                        {
                            "step_id": "s1",
                            "name": "Launch Calc",
                            "tool_name": "open_application",
                            "input_payload": {"app_name": "calculator"},
                        }
                    ],
                )
                step = (
                    await db.execute(
                        select(WorkflowStepExecution).where(WorkflowStepExecution.workflow_id == wf.id)
                    )
                ).scalar_one()
                wf_res = await WorkflowEngineService.run_step(db, owner.id, step, {})
                assert wf_res["status"] == "blocked"

            with patch.object(settings, "COMPUTER_USE_LOCAL_AGENT_ENABLED", True):
                kb_res = await SendKeyboardInputTool().execute(db, owner.id, {"text": "hello"})
                assert kb_res["status"] == "unsupported"
                assert kb_res["verified"] is False
                mouse_res = await SimulateMouseActionTool().execute(db, owner.id, {"action": "click"})
                assert mouse_res["status"] == "unsupported"
                assert mouse_res["verified"] is False

            # Cross-user goal milestone compensation must be blocked
            goal = Goal(user_id=owner.id, title="Owner Private Goal", role_context="personal")
            db.add(goal)
            await db.flush()
            ms = Milestone(goal_id=goal.id, title="Private Milestone")
            db.add(ms)
            await db.commit()

            comp_res = await CreateGoalTool().compensate(db, attacker.id, {"goal_id": str(goal.id)})
            assert comp_res.get("success") is False
            assert "unauthorized" in (comp_res.get("error") or "").lower()
            still_exists = (await db.execute(select(Milestone).where(Milestone.id == ms.id))).scalar_one_or_none()
            assert still_exists is not None

            # Cross-user FK passed to execute_approved_tool must be blocked by AIActionPolicyGateway
            exec_res = await execute_approved_tool(
                db,
                attacker.id,
                "create_task",
                {"title": "Injected subtask", "goal_id": str(goal.id)},
            )
            assert exec_res["status"] == "blocked"
        finally:
            await db.execute(delete(WorkflowStepExecution))
            await db.execute(delete(WorkflowExecution).where(WorkflowExecution.user_id.in_([owner.id, attacker.id])))
            await db.execute(delete(Milestone))
            await db.execute(delete(Goal).where(Goal.user_id.in_([owner.id, attacker.id])))
            await db.execute(delete(User).where(User.id.in_([owner.id, attacker.id])))
            await db.commit()
