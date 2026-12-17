import hashlib
from typing import Any, Dict, List, Optional
import uuid
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.ai.embeddings import generate_embedding_with_status
from app.ai.memory_service import _keyword_score, _tokenize, has_vector_support
from app.models.ai_system import KnowledgeDocument, Memory


async def ingest_document(
    db: AsyncSession,
    user_id: uuid.UUID,
    title: str,
    content: str,
    role_context: str = "personal",
    chunk_size: int = 500,
    metadata: Optional[Dict[str, Any]] = None,
    project_id: Optional[uuid.UUID] = None,
) -> List[KnowledgeDocument]:
    """Ingest a knowledge document with SHA-256 chunk deduplication and embedding metadata tracking."""
    words = content.split()
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [content]
    docs: List[KnowledgeDocument] = []

    for idx, chunk in enumerate(chunks):
        clean_chunk = chunk.strip()
        chunk_hash = hashlib.sha256(f"{user_id}:{title.strip()}:{clean_chunk}".encode("utf-8")).hexdigest()

        existing_res = await db.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.user_id == user_id,
                KnowledgeDocument.content_hash == chunk_hash,
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing:
            docs.append(existing)
            continue

        emb_res = await generate_embedding_with_status(f"{title}\n{clean_chunk}")
        doc_meta = dict(metadata or {})
        doc_meta.update({
            "chunk_index": idx,
            "total_chunks": len(chunks),
            "embedding_provider": emb_res.provider,
            "embedding_model": emb_res.model if emb_res.available else None,
            "embedding_dimensions": len(emb_res.vector) if emb_res.vector else None,
            "embedding_available": emb_res.available,
        })

        doc = KnowledgeDocument(
            user_id=user_id,
            project_id=project_id,
            title=title.strip(),
            role_context=role_context,
            chunk_index=idx,
            content=clean_chunk,
            content_hash=chunk_hash,
            metadata_json=doc_meta,
            embedding=emb_res.vector,
        )
        db.add(doc)
        docs.append(doc)

    await db.commit()
    for d in docs:
        await db.refresh(d)
    return docs


async def retrieve_context_for_query(
    db: AsyncSession,
    user_id: uuid.UUID,
    query: str,
    role_context: Optional[str] = None,
    top_k: int = 4,
    project_id: Optional[uuid.UUID] = None,
    include_memories: bool = True,
) -> List[Dict[str, Any]]:
    """Retrieve grounded knowledge chunks & memories via semantic similarity or keyword scoring with citations."""
    has_vec = await has_vector_support(db)
    emb_res = await generate_embedding_with_status(query) if has_vec else None
    semantic_ready = bool(has_vec and emb_res and emb_res.available and emb_res.vector is not None)
    results: List[Dict[str, Any]] = []
    q_tokens = _tokenize(query)

    doc_base = select(KnowledgeDocument).where(KnowledgeDocument.user_id == user_id)
    if project_id is not None:
        doc_base = doc_base.where(KnowledgeDocument.project_id == project_id)

    doc_rows: List[KnowledgeDocument] = []
    doc_mode = "keyword_fallback"
    if semantic_ready and emb_res and emb_res.vector is not None:
        try:
            doc_stmt = (
                doc_base.where(KnowledgeDocument.embedding.is_not(None))
                .order_by(KnowledgeDocument.embedding.cosine_distance(emb_res.vector))
                .limit(top_k)
            )
            doc_rows = list((await db.execute(doc_stmt)).scalars().all())
            if doc_rows:
                doc_mode = "semantic_vector"
        except Exception:
            await db.rollback()

    if not doc_rows:
        candidates = list(
            (await db.execute(doc_base.order_by(KnowledgeDocument.created_at.desc()).limit(max(top_k * 6, 30))))
            .scalars()
            .all()
        )
        scored = [
            (d, _keyword_score(q_tokens, f"{d.title} {d.content}"))
            for d in candidates
        ]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        doc_rows = [d for d, score in scored[:top_k] if score > 0 or not q_tokens]
        if not doc_rows and scored:
            doc_rows = [d for d, _ in scored[:top_k]]

    for d in doc_rows:
        score = round(_keyword_score(q_tokens, f"{d.title} {d.content}"), 3) if q_tokens else 0.5
        results.append({
            "id": str(d.id),
            "source_type": "document",
            "title": d.title,
            "content": d.content,
            "snippet": d.content[:220],
            "project_id": str(d.project_id) if d.project_id else None,
            "role_context": d.role_context,
            "chunk_index": d.chunk_index,
            "score": score,
            "retrieval_mode": doc_mode,
        })

    if include_memories:
        mem_base = select(Memory).where(Memory.user_id == user_id)
        if role_context and role_context != "all":
            mem_base = mem_base.where(Memory.role_context.in_([role_context, "personal"]))

        mem_rows: List[Memory] = []
        mem_mode = "keyword_fallback"
        if semantic_ready and emb_res and emb_res.vector is not None:
            try:
                mem_stmt = (
                    mem_base.where(Memory.embedding.is_not(None))
                    .order_by(Memory.embedding.cosine_distance(emb_res.vector))
                    .limit(top_k)
                )
                mem_rows = list((await db.execute(mem_stmt)).scalars().all())
                if mem_rows:
                    mem_mode = "semantic_vector"
            except Exception:
                await db.rollback()

        if not mem_rows:
            candidates = list(
                (await db.execute(mem_base.order_by(Memory.created_at.desc()).limit(max(top_k * 6, 30))))
                .scalars()
                .all()
            )
            mem_rows = sorted(
                candidates,
                key=lambda m: _keyword_score(q_tokens, m.content, float(m.importance_score or 0.0)),
                reverse=True,
            )[:top_k]

        for m in mem_rows:
            results.append({
                "id": str(m.id),
                "source_type": "memory",
                "title": f"Memory ({m.category})",
                "content": m.content,
                "snippet": m.content[:220],
                "role_context": m.role_context,
                "importance": m.importance_score,
                "confidence": m.confidence,
                "is_verified": m.is_verified,
                "retrieval_mode": mem_mode,
            })

    return results


async def delete_knowledge_document(
    db: AsyncSession,
    user_id: uuid.UUID,
    doc_id: uuid.UUID,
) -> bool:
    stmt = delete(KnowledgeDocument).where(KnowledgeDocument.id == doc_id, KnowledgeDocument.user_id == user_id)
    res = await db.execute(stmt)
    await db.commit()
    return res.rowcount > 0
