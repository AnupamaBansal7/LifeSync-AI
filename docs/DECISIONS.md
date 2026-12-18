# LifeSync AI 5.0 — Architecture Decision Records (ADRs)

## ADR-001: Modular Monolith over Microservices
- **Context:** LifeSync AI spans auth, tasks, goals, projects, habits, calendar, inbox, focus, AI orchestration, RAG, and automations.
- **Decision:** Keep a single FastAPI modular monolith (`backend/app`) plus separate ARQ worker/scheduler processes sharing PostgreSQL and Redis.
- **Rationale:** Enables ACID cross-domain transactions (e.g., task completion recalculating milestone, project, and goal progress in one transaction) and avoids distributed failure complexity.

## ADR-002: Hybrid Auth Session Architecture (In-Memory Access JWT + HttpOnly Refresh Cookie + Bearer Compatibility)
- **Context:** Currently, `localStorage` holds long-lived access tokens and refresh tokens are stateless JWTs without revocation or rotation.
- **Decision:** Move primary web authentication to short-lived in-memory access tokens + HttpOnly `SameSite=Lax` refresh cookies backed by a database `refresh_sessions` table (storing SHA-256 token hashes, rotation chain, device metadata, and revocation flags). Retain Bearer refresh body support optionally for non-cookie clients/tests while enforcing rotation and revocation on all refresh tokens.
- **Rationale:** Eliminates XSS theft of persistent credentials from `localStorage`, enables multi-device session revocation, and preserves seamless testing and desktop compatibility.

## ADR-003: Deterministic Algorithms for Scheduling, Capacity & Authorization; LLMs for Semantics
- **Context:** Relying on LLMs to invent schedules, calculate productivity scores, or guard tool access produces hallucinations and security gaps.
- **Decision:** All authorization (`core/authorization.py`, `ai/policy.py`), interval scheduling (`PlannerService`), streak math, workload math, and progress rollups use deterministic, unit-tested algorithms. LLMs are scoped to intent extraction, decomposition suggestions, summaries, and natural conversation.

## ADR-004: Internal Idempotent Domain Event & Outbox Pattern
- **Context:** Frontend/routes previously triggered disconnected side effects or skipped downstream updates entirely.
- **Decision:** Record domain events (`task.completed`, `milestone.completed`, `habit.completed`, `calendar.event_created`, `focus.session_completed`, `inbox.item_converted`) via a transactional `DomainEventService` with idempotency keys and recursion depth protection so domain updates remain consistent without infinite loops.

## ADR-005: Explicit Degraded Mode Instead of Silent Fake Fallbacks
- **Context:** Existing code silently returned hardcoded projects (`proj-1`), mock emails, SHA-256 hash vectors as semantic embeddings, and fake `"Automation Executed"` notifications.
- **Decision:** Never fabricate success or mock data in production. When OpenAI/Ollama, OAuth, or Redis is unavailable, return explicit structured status (`provider_unavailable`, `not_connected`, `keyword_fallback`) and render clear actionable states in the UI.
