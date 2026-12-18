import uuid
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, func, select

from app.main import app
from app.db.session import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.models.ai_system import KnowledgeDocument
from app.models.productivity import Project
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


async def test_phase7_conversation_crud_streaming_and_isolation():
    alice, alice_tok = await _create_user("conv7a")
    bob, bob_tok = await _create_user("conv7b")
    h_alice = {"Authorization": f"Bearer {alice_tok}"}
    h_bob = {"Authorization": f"Bearer {bob_tok}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            c_res = await client.post(
                "/api/v1/agents/conversations",
                json={"title": "FastAPI Plan", "active_role": "personal"},
                headers=h_alice,
            )
            assert c_res.status_code == 201
            cid = c_res.json()["id"]

            # Rename & search
            ren = await client.patch(
                f"/api/v1/agents/conversations/{cid}",
                json={"title": "FastAPI 30-Day Plan"},
                headers=h_alice,
            )
            assert ren.status_code == 200
            assert ren.json()["title"] == "FastAPI 30-Day Plan"

            listed = await client.get("/api/v1/agents/conversations?q=FastAPI", headers=h_alice)
            assert len(listed.json()) == 1

            # Bob cannot rename or delete Alice's conversation
            assert (
                await client.patch(f"/api/v1/agents/conversations/{cid}", json={"title": "Hack"}, headers=h_bob)
            ).status_code == 404
            assert (
                await client.delete(f"/api/v1/agents/conversations/{cid}", headers=h_bob)
            ).status_code == 404

            # SSE Stream works and persists messages
            stream_res = await client.post(
                "/api/v1/agents/chat/stream",
                json={"message": "Create a task to study FastAPI routers tomorrow", "conversation_id": cid, "active_role": "personal"},
                headers=h_alice,
            )
            assert stream_res.status_code == 200
            assert '"type": "meta"' in stream_res.text
            assert '"type": "done"' in stream_res.text

            msgs = await client.get(f"/api/v1/agents/conversations/{cid}/messages", headers=h_alice)
            assert msgs.status_code == 200
            assert len(msgs.json()) >= 2

            # Archive hides from default list
            arch = await client.patch(
                f"/api/v1/agents/conversations/{cid}",
                json={"is_archived": True},
                headers=h_alice,
            )
            assert arch.status_code == 200
            assert len((await client.get("/api/v1/agents/conversations", headers=h_alice)).json()) == 0
            assert len((await client.get("/api/v1/agents/conversations?include_archived=true", headers=h_alice)).json()) == 1

            # Delete cleanly
            del_r = await client.delete(f"/api/v1/agents/conversations/{cid}", headers=h_alice)
            assert del_r.status_code == 204
    finally:
        await _cleanup(alice.id, bob.id)


async def test_phase7_memory_lifecycle_rag_dedup_and_citations():
    alice, alice_tok = await _create_user("rag7a")
    bob, bob_tok = await _create_user("rag7b")
    h_alice = {"Authorization": f"Bearer {alice_tok}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            proj = (
                await client.post("/api/v1/projects", json={"name": "RAG Hub"}, headers=h_alice)
            ).json()
            proj_id = proj["id"]

            # Create + Edit Memory
            mem = (
                await client.post(
                    "/api/v1/memory",
                    json={"content": "Prefer 90-minute focus blocks in mornings", "category": "preference"},
                    headers=h_alice,
                )
            ).json()
            upd = await client.patch(
                f"/api/v1/memory/{mem['id']}",
                json={"content": "Prefer 60-minute deep work blocks before 11 AM", "is_verified": True},
                headers=h_alice,
            )
            assert upd.status_code == 200
            assert "60-minute" in upd.json()["content"]

            # Disable memory prevents new writes & filters memories from search
            dis = await client.post("/api/v1/memory/settings", json={"memory_enabled": False}, headers=h_alice)
            assert dis.status_code == 200
            blocked_mem = await client.post(
                "/api/v1/memory",
                json={"content": "Should fail when disabled", "category": "preference"},
                headers=h_alice,
            )
            assert blocked_mem.status_code == 400

            # Ingest project-scoped doc twice -> deduplicated!
            doc_payload = {
                "title": "PostgreSQL Partitioning Spec",
                "project_id": proj_id,
                "content": "Use declarative range partitioning on created_at columns for high-volume event tables.",
            }
            d1 = await client.post("/api/v1/knowledge/ingest", json=doc_payload, headers=h_alice)
            assert d1.status_code == 201
            d2 = await client.post("/api/v1/knowledge/ingest", json=doc_payload, headers=h_alice)
            assert d2.status_code == 201
            assert d1.json()[0]["id"] == d2.json()[0]["id"]

            # Grounded citation search excludes memories while memory_enabled=False and returns doc snippet
            cites = await client.get(
                f"/api/v1/knowledge/search?q=partitioning&project_id={proj_id}",
                headers=h_alice,
            )
            assert cites.status_code == 200
            rows = cites.json()
            assert len(rows) >= 1
            assert rows[0]["title"] == "PostgreSQL Partitioning Spec"
            assert rows[0]["source_type"] == "document"

            # Bob cannot delete Alice's doc
            assert (
                await client.delete(
                    f"/api/v1/knowledge/{d1.json()[0]['id']}",
                    headers={"Authorization": f"Bearer {bob_tok}"},
                )
            ).status_code == 404

        async with AsyncSessionLocal() as db:
            cnt = (
                await db.execute(select(func.count(KnowledgeDocument.id)).where(KnowledgeDocument.user_id == alice.id))
            ).scalar()
            assert cnt == 1
    finally:
        await _cleanup(alice.id, bob.id)
