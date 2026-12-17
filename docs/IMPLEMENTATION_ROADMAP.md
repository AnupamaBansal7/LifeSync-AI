# LifeSync AI 5.0 — Phased Implementation Roadmap

This roadmap governs the incremental transformation of LifeSync AI into a production-ready Adaptive Personal Intelligence OS. Each phase has strict acceptance criteria and cannot be marked `VERIFIED` until automated checks pass.

---

## Phase 0 — Repository Audit & Implementation Planning
- **Goal:** Complete codebase inspection, establish baseline metrics, and author living architecture/audit/progress documents on branch `feat/lifesync-v5-production-transformation`.
- **Acceptance Criteria:**
  - All 9 documents created and accurate against actual repository files.
  - Baseline pytest (`55 passed`) & frontend build/lint captured.
  - Committed cleanly before Phase 1 edits.

## Phase 1 — Critical Security & Deployment Hardening
- **Goal:** Eliminate authentication, isolation, OAuth, AI policy, privacy, and production-config defects.
- **Work Packages:**
  - **1.1 Auth & Sessions:** Add `RefreshSession` + verification/reset tokens, rotation & reuse revocation, logout revocation, HttpOnly cookie + CSRF protection + in-memory frontend token & single-flight axios refresh interceptor, auth rate limiting, email verification & password reset endpoints.
  - **1.2 Ownership & Isolation:** Add `core/authorization.py`, patch `workflows.py` (`/resume`, `/cancel`) and `agents_memory.py` conversation messages, validate all FK IDs (`project_id`, `goal_id`, `parent_task_id`, `depends_on_id`, `task_id`) on creation/update and in AI tools.
  - **1.3 OAuth & Integrations Security:** Fernet token encryption at rest, HMAC signed OAuth `state` + PKCE + redirect URL validation, strict dev-gating of `/mock-connect` and fake code exchanges, real connection verification.
  - **1.4 AI Action Policy Gateway:** Create `ai_policy.py` with centralized tool permission validation, parameter validation, tool-call caps, untrusted-data delimiters, and gating desktop computer-use behind explicit local-agent mode.
  - **1.5 Privacy & Audit Controls:** `AuditLog` model, `DELETE /users/me`, `GET /users/me/export`, `DELETE /agents/memory/{id}`, log redaction, upload size/type validation.
  - **1.6 Production Config & Docker:** Startup secret validation (`APP_ENV=production`), `.env.example`, hardened `docker-compose.prod.yml` with `worker` and `scheduler` services, `/ready` readiness check.
- **Acceptance Criteria:** Security integration suite passes verifying cross-user 403/404 across all domains, token rotation/reuse detection, encrypted integration tokens, and production boot validation.

## Phase 2 — Eliminate Fake, Simulated & Misleading Functionality
- **Goal:** Remove all fabricated fallback data, fake habit matrices, placeholder integration outputs, silent hash embeddings, and unconditional automation claims.
- **Work Packages:**
  - Remove `MyWorkspaceView.tsx` mock `proj-1` fallback and repair `/projects` filter + notes/decisions schemas.
  - Replace `HabitsView.tsx` hardcoded 7-day grid with real timezone-aware `HabitLog` history & interactive check-in/undo/skip.
  - Gate or remove `integrations_service.py` `mock_emails` / `mock_events` / `mock_files` / `mock_messages` so disconnected integrations clearly report `not_connected` / `sync_error` rather than fake emails/events.
  - Refactor `embeddings.py` so missing/unavailable embedding providers return explicit degraded status + model metadata instead of silent SHA-256 vectors; support hybrid keyword+vector fallback explicitly flagged as `retrieval_mode: keyword_fallback`.
  - Fix `automation_runner.py` and `automations.py` `/trigger` so triggers evaluate real conditions and execute real handlers; remove frontend `/system/health` offline fake payload in `SettingsView.tsx`.
  - Remove redundant/unmounted legacy files in `backend/app/api/v1/` (`assistant.py`, `goals.py`, `habits.py`, `memory.py`).
- **Acceptance Criteria:** Zero silent mock fallbacks in production paths; real errors/degraded states surface cleanly in UI and API responses.

## Phase 3 — Frontend Routing, Server State & Design System
- **Goal:** Refactor the frontend from a single-file state monolith into a clean, routed, cached, accessible, dual-theme application.
- **Work Packages:**
  - Install `react-router-dom`, `@tanstack/react-query`, and Vitest + Testing Library for frontend testing.
  - Implement centralized `AuthProvider`, protected routes, lazy-loaded route modules (`/today`, `/inbox`, `/planner`, `/tasks/:id?`, `/projects/:id?`, `/goals/:id?`, `/habits`, `/focus`, `/insights`, `/assistant/:id?`, `/knowledge/:id?`, `/automations/:id?`, `/settings/*`, `*` 404).
  - Replace `App.tsx` 15-endpoint `Promise.all` with feature-level TanStack Query hooks, query keys, optimistic updates, error/loading states, and auth cache clearing.
  - Establish semantic CSS design tokens (Dark: `#0B1020`/`#131B2C`/`#1D283A`/`#818CF8`, Light: `#F7F8FC`/`#FFFFFF`/`#EEF1F7`/`#4F46E5`) with theme persistence, `ui/` primitives, calm redesigned navigation (`DAILY`, `GROWTH & WORK`, `INTELLIGENCE`, `SYSTEM`), and mobile responsive drawer/bottom-nav.
- **Acceptance Criteria:** `npm run build` produces code-split chunks; deep links, back/forward, light/dark modes, and mobile layouts work; frontend unit tests pass.

## Phase 4 — Actionable Today Dashboard
- **Goal:** Replace generic Command Center with an actionable Today hub answering what to do now, what's at risk, and capacity.
- **Work Packages:** Grounded persistent daily briefing (`DailyBriefing`), explainable priority scoring engine, interactive daily timeline, real workload capacity vs. working-hours bar, live habit check-ins, goal/project blockers, unified AI Action Center, move 3D AI Core to optional personalization.

## Phase 5 — Universal Life Inbox
- **Goal:** Persistent capture-to-conversion pipeline (`InboxItem` model, migration, AI/manual structured classifier, triage UI, global `Ctrl+Shift+M`/Quick Capture modal, idempotent conversion into Task/Goal/Project/Habit/Event/Knowledge/Note/Reminder with back-links).

## Phase 6 — Interconnected Productivity Domain & Domain Events
- **Goal:** Connect Projects ↔ Goals ↔ Milestones ↔ Tasks ↔ Habits ↔ Calendar ↔ Focus Sessions via foreign keys, circular dependency prevention, recurrence generation, project detail workspaces (`/projects/:id`), goal progress cascade, persistent `FocusSession` timer, and idempotent `DomainEvent` bus.

## Phase 7 — Persistent Unified AI Assistant, RAG & Action Proposals
- **Goal:** Unify Main Assistant and Floating Contextual Companion around shared backend conversation/streaming/cancel/retry APIs; modularize `orchestrator.py` into focused pipeline modules; enrich `ShadowExecutionService` action cards (editable preview, idempotency keys, verification, revert); upgrade Memory & RAG (category lifecycle, confidence, citations, deduplication, consent/delete).

## Phase 8 — Constraint-Aware Adaptive Planner
- **Goal:** Deterministic interval/topological scheduling engine respecting fixed events, locked blocks, working hours, breaks, dependencies, and timezone; partial scheduling + infeasibility explanations; conflict detection & adaptive replanning proposals; `/planner` interactive UI.

## Phase 9 — Autonomous Reliable Automations & Background Workers
- **Goal:** Unify triggers, conditions, ARQ Redis workers + persistent scheduler loop (`next_run_at`, execution leases, retries, dead-letter tracking), real action execution, autonomy levels (1/2/3), dry-run & monitoring UI.

## Phase 10 — Weekly Reviews, Workload Intelligence & Analytics
- **Goal:** Personalized capacity calculation, evidence-based behavioral patterns, persistent `WeeklyReview` with actionable next-week proposals, real time-series analytics & heatmaps.

## Phase 11 — Cross-Module Intelligence & Context Services
- **Goal:** Reusable cross-domain context builders (`ProjectContext`, `GoalContext`, `DailyPlanningContext`) powering page-aware AI assistance across the app.

## Phase 12 — External Integrations Hardening
- **Goal:** Harden Google Calendar (external ID sync + deduplication), Gmail (authorized commitment extraction into Inbox), Google Drive (document import into Knowledge), Outlook, and honest status/sync for GitHub/Notion with controlled test fixtures.

## Phase 13 — Simplification & Onboarding Polish
- **Goal:** Streamline onboarding to 4 purposeful steps, move developer agent catalog/training dataset export into advanced settings, ensure consistent single notification center, update desktop companion or mark experimental.

## Phase 14 — Performance, Observability, Docs & E2E Verification
- **Goal:** DB index audit & N+1 fixes, bundle optimization, structured logging with correlation IDs, Playwright E2E workflows A–J, updated `README.md`, `TESTING_REPORT.md`, final PR summary.
