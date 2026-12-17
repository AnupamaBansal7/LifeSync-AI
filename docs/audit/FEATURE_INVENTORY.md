# LifeSync AI 5.0 — Feature Inventory & Status Classification

**Classification Key:**
- **Fully functional:** End-to-end DB + Service + API + Auth + Frontend verified with real data.
- **Partially functional:** Works for core path but missing constraints, edge cases, UI controls, or has schema/logic defects.
- **Frontend-only / Backend-only:** Exists on one side without full stack integration.
- **Simulated or mock:** Relies on hardcoded sample data, dummy tokens, or fake completion states.
- **Broken:** Fails due to schema mismatch, missing endpoint, or runtime bug.
- **Redundant:** Duplicate or unmounted module overlapping active code.
- **Experimental:** Prototype functionality not hardened for production.
- **Missing:** Required for LifeSync AI 5.0 vision and not yet implemented.

| Domain / Feature | Current Location(s) | Status | Key Gaps & Findings |
| :--- | :--- | :--- | :--- |
| **User Registration & Login** | `api/v1/auth.py`, `core/security.py`, `App.tsx` | **Partially functional** | Missing email verification, forgot/reset password, brute-force rate limit, token revocation/rotation, HttpOnly cookies, logout revocation. |
| **Multi-Role & Onboarding** | `api/v1/users.py`, `OnboardingWizard.tsx` | **Partially functional** | Works, but 6-step onboarding is heavy; missing account deletion & comprehensive data export. |
| **Today / Command Center** | `api/v1/dashboard.py`, `PersonalizedDashboard.tsx` | **Partially functional** | Uses real queries, but couples with hardcoded insights, heuristic score (`50 + ratio`), email simulation fallback, and 3D Core dominance. |
| **Universal Life Inbox** | — | **Missing** | No persistent capture model, natural-language classifier, triage state machine, or multi-domain conversion pipeline. |
| **Tasks & Kanban** | `api/v1/tasks.py`, `TasksView.tsx` | **Partially functional** | Basic CRUD + Kanban work, but lacks circular-dependency checks, actual vs. estimated tracking, checklist UI, recurrence generator, cross-domain cascade, FK ownership validation. |
| **Projects Workspace** | `api/v1/projects.py`, `MyWorkspaceView.tsx` | **Broken / Simulated or mock** | `MyWorkspaceView.tsx` has mock `proj-1` fallback, sends `{ note }` vs `{ title, content }` (broken), sends `?role_context=` vs `?role=` (filter broken), hardcoded progress missing real calculation, N+1 queries. |
| **Goals & Milestones** | `api/v1/goals_habits.py`, `GoalsView.tsx` | **Partially functional** | Milestones recompute progress, but lacks goal-linked tasks/habits/projects UI, risk detection, delete goal endpoint, and FK ownership checks. |
| **Habits & Consistency** | `api/v1/goals_habits.py`, `HabitsView.tsx` | **Simulated or mock** | Backend logs `HabitLog` & computes streaks, but `HabitsView.tsx` displays a hardcoded 7-day mockup (`idx === 6`), lacks undo/skip/pause/heatmap/timezone-aware weekday schedules. |
| **Calendar & Time Blocking** | `api/v1/calendar.py`, `CalendarView.tsx` | **Partially functional** | Basic CRUD & views exist; missing edit (`PATCH`), drag-and-drop reschedule, conflict detection, working-hour constraints, task-block sync, external sync deduplication. |
| **Constraint-Aware Adaptive Planner** | `orchestrator.py` (basic time blocks), `calendar.py` | **Missing** | No deterministic interval/dependency/working-hours constraint scheduler, infeasibility reporting, or adaptive replanning proposals. |
| **Focus Mode / Sessions** | — | **Missing** | No persistent focus timer, distraction capture, break tracking, actual-duration logging, or task/analytics linkage. |
| **AI Assistant & Conversations** | `api/v1/agents_memory.py`, `AIAssistantWorkspace.tsx`, `FloatingAIPet.tsx` | **Partially functional** | Conversations persist, but frontend lacks conversation switcher/search/rename/delete/streaming/stop/retry; `FloatingAIPet` & `AIAssistantWorkspace` duplicate chat state separately. |
| **Orchestrator & Supervisor** | `ai/orchestrator.py`, `services/supervisor_agent.py` | **Partially functional** | 1,943-line brittle regex/hybrid router; some paths bypass `ShadowExecutionService` & `supervisor_agent.py` lacks structured LLM output validation and centralized AI policy gateway. |
| **Agentic Zero-Form Intake** | `api/v1/intake.py`, `agentic_intake_service.py`, `ClarificationCard.tsx` | **Partially functional** | Works cleanly with `ShadowExecutionService`, needs tighter integration with new Inbox/Planner/Domain rules. |
| **Shadow Execution & Approvals** | `api/v1/executions.py`, `shadow_execution_service.py`, `ShadowDiffCard.tsx` | **Fully functional** (core) | Strong dry-run & rollback foundation; needs unified approval model with `ActionApproval` and idempotency keys. |
| **Memory & Semantic RAG** | `ai/embeddings.py`, `memory_service.py`, `rag_service.py`, `MemoryView.tsx` | **Simulated or mock** | `embeddings.py` silently generates SHA-256 hash vectors on missing/failed OpenAI key; lacks model metadata/versioning, hybrid BM25+vector scoring, deduplication, delete confirmation, and explicit degraded status. |
| **Automations Engine** | `api/v1/automations.py`, `automation_runner.py`, `AutomationsView.tsx` | **Simulated or mock** | Schedule uses hardcoded 6h cooldown; `habit_missed` & `deadline_approaching` return `True` unconditionally; actions only emit fake Notifications; `/system/health` has offline mock fallback in frontend. |
| **DAG Workflow Engine** | `api/v1/workflows.py`, `workflow_engine.py` | **Partially functional** | Topological step execution works, but `/resume` & `/cancel` lack user ownership check and there is no unified integration with `AutomationRule` / ARQ workers. |
| **Background Workers & Scheduler** | `workers/tasks.py` | **Backend-only / Incomplete** | Two async functions exist, no ARQ `WorkerSettings`, no cron runner, no Redis container in CI/prod worker topology, no execution leases or retries. |
| **Weekly Life Reviews & Workload** | `api/v1/analytics.py`, `AnalyticsView.tsx` | **Missing / Partial** | Basic counts exist in `/analytics/overview`; no persistent `WeeklyReview` model, time-series charts, personalized capacity/overcommitment calculation, or behavioral pattern evidence. |
| **Google & Microsoft Integrations** | `api/v1/integrations.py`, `email.py`, `integrations_service.py`, `IntegrationsView.tsx`, `EmailView.tsx` | **Simulated or mock** | Unconditional `/mock-connect`, plaintext token storage, unsigned `state=user_id`, hardcoded mock emails/events/files returned on mock tokens or missing OAuth. |
| **GitHub & Notion Integrations** | `integrations.py`, `IntegrationsView.tsx` | **Mock / Missing** | Listed in `KNOWN_INTEGRATIONS`, connected only via `/mock-connect` with zero sync logic. |
| **Desktop Companion & Computer Use** | `desktop/pet_companion.py`, `computer_use_tools.py` | **Experimental / Broken** | Pings nonexistent `/roles/default`, lacks device pairing/auth, cloud backend shouldn't run Win32 `ctypes`/`subprocess` on host in multi-tenant prod without local agent gating. |
| **Unmounted Legacy Routers** | `api/v1/assistant.py`, `goals.py`, `habits.py`, `memory.py` | **Redundant** | Unmounted legacy files left in `api/v1/`. |
| **Frontend Routing & Query Cache** | `App.tsx`, `lib/api.ts` | **Missing** | No URL routing (`react-router-dom`), no `@tanstack/react-query`, monolithic 15-endpoint fetch, no light mode tokens, no frontend automated tests. |
