import uuid
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.productivity import Project, Task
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


async def test_inbox_capture_classification_and_idempotent_conversion():
    user, token = await _create_user("inbox1")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            raw_text = "I need to submit the project report before next Monday and spend two hours reviewing it"
            cap = await client.post("/api/v1/inbox", json={"raw_content": raw_text, "source": "web"}, headers=headers)
            assert cap.status_code == 201
            item = cap.json()
            assert item["raw_content"] == raw_text
            assert item["proposed_entity_type"] == "task"
            assert item["extracted_payload"]["estimated_minutes"] == 120
            assert item["extracted_payload"]["priority"] == "high"
            assert item["extracted_payload"]["deadline_iso"] is not None
            assert item["status"] == "ready_for_review"

            # Edit extracted title before converting
            edited = await client.patch(
                f"/api/v1/inbox/{item['id']}",
                json={"extracted_payload": {"title": "Submit Q4 project report"}},
                headers=headers,
            )
            assert edited.status_code == 200
            assert edited.json()["extracted_payload"]["title"] == "Submit Q4 project report"

            # Convert to Task
            conv1 = await client.post(
                f"/api/v1/inbox/{item['id']}/convert",
                json={"entity_type": "task"},
                headers=headers,
            )
            assert conv1.status_code == 200
            c1 = conv1.json()
            assert c1["already_converted"] is False
            assert c1["entity_type"] == "task"

            # Retry convert -> idempotent (no duplicate task)
            conv2 = await client.post(
                f"/api/v1/inbox/{item['id']}/convert",
                json={"entity_type": "task"},
                headers=headers,
            )
            assert conv2.status_code == 200
            c2 = conv2.json()
            assert c2["already_converted"] is True
            assert c2["entity_id"] == c1["entity_id"]

        async with AsyncSessionLocal() as db:
            count_res = await db.execute(select(func.count(Task.id)).where(Task.user_id == user.id))
            assert count_res.scalar() == 1
    finally:
        await _cleanup(user.id)


async def test_inbox_tenant_isolation_fk_ownership_and_llm_failure_recovery():
    alice, alice_tok = await _create_user("alice")
    bob, bob_tok = await _create_user("bob")
    try:
        async with AsyncSessionLocal() as db:
            bob_proj = Project(user_id=bob.id, name="Bob Secret Project", role_context="personal")
            db.add(bob_proj)
            await db.commit()
            await db.refresh(bob_proj)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            cap = await client.post(
                "/api/v1/inbox",
                json={"raw_content": "https://fastapi.tiangolo.com/tutorial/ reference docs", "auto_classify": True},
                headers={"Authorization": f"Bearer {alice_tok}"},
            )
            assert cap.status_code == 201
            item = cap.json()
            assert item["proposed_entity_type"] == "knowledge"

            # Bob cannot read, update, convert, or delete Alice's item
            for method, url in [
                ("get", f"/api/v1/inbox/{item['id']}"),
                ("patch", f"/api/v1/inbox/{item['id']}"),
                ("post", f"/api/v1/inbox/{item['id']}/convert"),
                ("delete", f"/api/v1/inbox/{item['id']}"),
            ]:
                kwargs = {"headers": {"Authorization": f"Bearer {bob_tok}"}}
                if method in ("patch", "post"):
                    kwargs["json"] = {}
                r = await getattr(client, method)(url, **kwargs)
                assert r.status_code == 404

            # Alice cannot link Bob's project_id on conversion
            bad_fk = await client.post(
                f"/api/v1/inbox/{item['id']}/convert",
                json={"entity_type": "task", "project_id": str(bob_proj.id)},
                headers={"Authorization": f"Bearer {alice_tok}"},
            )
            assert bad_fk.status_code in (403, 404)

            # Force strict LLM failure cleanly records error and keeps item recoverable
            fail_cls = await client.post(
                f"/api/v1/inbox/{item['id']}/classify?force_llm_only=true",
                headers={"Authorization": f"Bearer {alice_tok}"},
            )
            assert fail_cls.status_code == 200
            assert fail_cls.json()["status"] == "failed"
            assert fail_cls.json()["last_error"] is not None
    finally:
        await _cleanup(alice.id, bob.id)
