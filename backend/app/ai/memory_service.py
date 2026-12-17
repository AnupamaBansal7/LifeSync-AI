import re
from typing import Iterable, List, Optional
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import generate_embedding_with_status
from app.models.ai_system import KnowledgeDocument, Memory

_HAS_VECTOR_SUPPORT: Optional[bool] = None


async def has_vector_support(db: AsyncSession) -> bool:
    global _HAS_VECTOR_SUPPORT
    if _HAS_VECTOR_SUPPORT is not None:
        return _HAS_VECTOR_SUPPORT
    dialect_name = db.bind.dialect.name if db.bind else ""
    if "sqlite" in dialect_name:
        _HAS_VECTOR_SUPPORT = False
        return False
    try:
        from sqlalchemy import text
        res = await db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        _HAS_VECTOR_SUPPORT = (res.scalar() is not None)
    except Exception:
        _HAS_VECTOR_SUPPORT = False
    return _HAS_VECTOR_SUPPORT


def _tokenize(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{2,}", (text or "").lower())}


def _keyword_score(query_tokens: set[str], text: str, bonus: float = 0.0) -> float:
    if not query_tokens:
        return bonus
    doc_tokens = _tokenize(text)
    overlap = len(query_tokens & doc_tokens)
    return overlap * 2.0 + bonus


async def store_memory(
    db: AsyncSession,
    user_id: uuid.UUID,
    content: str,
    category: str = "preference",
    role_context: str = "personal",
    importance_score: float = 0.7,
    source: str = "conversation",
    consent_for_training: bool = False,
) -> Memory:
    emb_res = await generate_embedding_with_status(content)
    mem = Memory(
        user_id=user_id,
        category=category,
        role_context=role_context,
        content=content.strip(),
        importance_score=importance_score,
        source=source,
        consent_for_training=consent_for_training,
        embedding=emb_res.vector,
    )
    db.add(mem)
    await db.commit()
    await db.refresh(mem)
    return mem


async def retrieve_relevant_memories(
    db: AsyncSession,
    user_id: uuid.UUID,
    query: str,
    role_context: Optional[str] = None,
    limit: int = 5,
) -> List[Memory]:
    stmt = select(Memory).where(Memory.user_id == user_id)
    if role_context and role_context != "all":
        stmt = stmt.where(Memory.role_context.in_([role_context, "personal"]))

    vec_supported = await has_vector_support(db)
    emb_res = await generate_embedding_with_status(query) if vec_supported else None

    if vec_supported and emb_res and emb_res.available and emb_res.vector is not None:
        try:
            stmt_vec = (
                stmt.where(Memory.embedding.is_not(None))
                .order_by(Memory.embedding.cosine_distance(emb_res.vector))
                .limit(limit)
            )
            res = await db.execute(stmt_vec)
            rows = list(res.scalars().all())
            if rows:
                return rows
        except Exception:
            await db.rollback()

    # Honest keyword + importance ranking when semantic vector search is unavailable or records lack embeddings
    fallback_stmt = stmt.order_by(Memory.created_at.desc()).limit(max(limit * 6, 30))
    res = await db.execute(fallback_stmt)
    candidates = list(res.scalars().all())
    q_tokens = _tokenize(query)
    scored = sorted(
        candidates,
        key=lambda m: _keyword_score(q_tokens, m.content, float(m.importance_score or 0.0)),
        reverse=True,
    )
    return scored[:limit]


async def ingest_knowledge_text(
    db: AsyncSession,
    user_id: uuid.UUID,
    title: str,
    content: str,
    role_context: str = "personal",
    chunk_size: int = 700,
    project_id: Optional[uuid.UUID] = None,
) -> List[KnowledgeDocument]:
    words = content.split()
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [content]
    created_docs: List[KnowledgeDocument] = []

    for idx, chunk in enumerate(chunks):
        emb_res = await generate_embedding_with_status(f"{title}: {chunk}")
        doc = KnowledgeDocument(
            user_id=user_id,
            project_id=project_id,
            title=title,
            role_context=role_context,
            chunk_index=idx,
            content=chunk,
            metadata_json={
                "total_chunks": len(chunks),
                "embedding_provider": emb_res.provider,
                "embedding_model": emb_res.model if emb_res.available else None,
                "embedding_available": emb_res.available,
            },
            embedding=emb_res.vector,
        )
        db.add(doc)
        created_docs.append(doc)

    await db.commit()
    for d in created_docs:
        await db.refresh(d)
    return created_docs


async def search_knowledge_docs(
    db: AsyncSession,
    user_id: uuid.UUID,
    query: str,
    limit: int = 3,
    project_id: Optional[uuid.UUID] = None,
) -> List[KnowledgeDocument]:
    base_stmt = select(KnowledgeDocument).where(KnowledgeDocument.user_id == user_id)
    if project_id is not None:
        base_stmt = base_stmt.where(KnowledgeDocument.project_id == project_id)

    vec_supported = await has_vector_support(db)
    emb_res = await generate_embedding_with_status(query) if vec_supported else None

    if vec_supported and emb_res and emb_res.available and emb_res.vector is not None:
        try:
            stmt = (
                base_stmt.where(KnowledgeDocument.embedding.is_not(None))
                .order_by(KnowledgeDocument.embedding.cosine_distance(emb_res.vector))
                .limit(limit)
            )
            res = await db.execute(stmt)
            rows = list(res.scalars().all())
            if rows:
                return rows
        except Exception:
            await db.rollback()

    fallback_stmt = base_stmt.order_by(KnowledgeDocument.created_at.desc()).limit(max(limit * 6, 30))
    res = await db.execute(fallback_stmt)
    candidates = list(res.scalars().all())
    q_tokens = _tokenize(query)
    scored = sorted(
        candidates,
        key=lambda d: _keyword_score(q_tokens, f"{d.title} {d.content}"),
        reverse=True,
    )
    return scored[:limit]
