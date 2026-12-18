# LifeSync AI 5.0 — Security Audit & Remediation Plan

**Audit Date:** 2026-12-17  
**Classification:** Internal Engineering Security Baseline

---

## 1. Critical & High Severity Vulnerabilities Identified

| ID | Severity | Component / File | Finding | Remediation Target (Phase 1) |
| :--- | :--- | :--- | :--- | :--- |
| **SEC-01** | **CRITICAL** | `backend/app/api/v1/workflows.py` (`L141-L170`) | `POST /workflows/{workflow_id}/resume` and `POST /workflows/{workflow_id}/cancel` call `WorkflowEngineService` without verifying `WorkflowExecution.user_id == current_user.id`. Any authenticated user can manipulate another user's workflow. | Enforce `user_id` ownership check in both `workflows.py` and `WorkflowEngineService`. Add cross-user tests. |
| **SEC-02** | **CRITICAL** | `backend/app/api/v1/integrations.py`, `integrations_service.py` | `/integrations/mock-connect` is enabled unconditionally in all environments; `exchange_google_code` / `exchange_microsoft_code` fabricate valid-looking `connected` records with `mock-token-*` when client secrets are absent. OAuth `state` is plaintext `user_id` (CSRF / account-link hijacking vulnerability), and tokens are stored unencrypted in PostgreSQL. | Disable `/mock-connect` outside explicit `APP_ENV=development` + `ALLOW_DEV_MOCKS=true`; implement HMAC-signed time-limited OAuth `state` + PKCE (`code_verifier`); encrypt OAuth tokens at rest using `Fernet` derived from dedicated encryption key / `SECRET_KEY`. |
| **SEC-03** | **HIGH** | `backend/app/core/config.py`, `docker-compose.prod.yml` | `SECRET_KEY` defaults to `"dev-insecure-secret-key-change-in-production-64chars"` and `docker-compose.prod.yml` falls back to `"lifesync-super-secret-key-production-change-me"`. Production starts even if `SECRET_KEY` is insecure or missing. | Fail fast at startup (`APP_ENV=production`) if `SECRET_KEY` is default, short (<32 chars), or `DEBUG=True`. Remove insecure fallback from `docker-compose.prod.yml`. |
| **SEC-04** | **HIGH** | `backend/app/api/v1/auth.py`, `frontend/src/lib/api.ts`, `App.tsx` | Long-lived access token (60 min) stored in `localStorage` (XSS exposure); stateless refresh tokens cannot be rotated or revoked on logout/compromise; no rate limiting / brute-force protection on login/register/reset; no email verification or password reset flow; CORS `allow_methods=["*"]`, `allow_headers=["*"]`. | Add persistent `RefreshSession` table supporting rotation, reuse detection, device tracking, and revocation; HttpOnly `Secure` refresh cookie + short-lived in-memory access token (with compatibility support for API bearer clients); CSRF double-submit / Origin check on cookie mutations; auth rate limiting; `POST /auth/logout`, `/forgot-password`, `/reset-password`, `/verify-email`. |
| **SEC-05** | **HIGH** | `backend/app/api/v1/tasks.py`, `goals_habits.py`, `calendar.py` | When creating/updating a `Task` with `project_id`, `goal_id`, `parent_task_id`, `depends_on_id`, or `CalendarEvent` with `task_id`, or `Goal` with `project_id`, ownership of referenced foreign entities is NOT validated. User A can link their task to User B's `goal_id` or `project_id`! | Create centralized ownership validation helpers in `backend/app/core/authorization.py` (`assert_owns_entity`) and enforce on every FK input across routers and AI tools. |
| **SEC-06** | **HIGH** | `backend/app/ai/orchestrator.py`, `supervisor_agent.py`, `tools/computer_use_tools.py` | No centralized AI action policy gateway; `OpenApplicationTool` / `SendKeyboardInputTool` / `SimulateMouseActionTool` run Win32 commands directly on the API server process; `memory_service.py` / RAG lacks explicit untrusted-data framing against indirect prompt injection from ingested docs or emails. | Implement `AIActionPolicyGateway` validating user permissions, role scopes, risk tier, tool rate limits, and desktop-agent local-only gating; wrap retrieved emails/docs in untrusted-content delimiters in prompts. |
| **SEC-07** | **MEDIUM** | `backend/app/api/v1/agents_memory.py` (`L106-L116`) | `GET /agents/conversations/{conversation_id}/messages` queries `Message.conversation_id == conversation_id, Message.user_id == current_user.id` instead of first asserting `Conversation` exists & belongs to user (returns `[]` instead of `404` on invalid/foreign conversation ID). | Verify conversation ownership explicitly and raise `404` if missing/unauthorized. |
| **SEC-08** | **MEDIUM** | `backend/app/api/v1/users.py`, `SettingsView.tsx` | Missing `DELETE /users/me` (account deletion), server-side `GET /users/me/export` (frontend only exports `user` object from React state!), `DELETE /memory/{id}` endpoint, and audit logging. | Implement `AuditLog` model + service, `GET /users/me/export`, `DELETE /users/me`, `DELETE /agents/memory/{id}`, and sanitized structured logging. |
| **SEC-09** | **MEDIUM** | `backend/app/ai/tools/task_tools.py` (`UpdateTaskStatusTool` etc.) | Verify every tool enforces `user_id` strictly and validates schema arguments cleanly via Pydantic/JSONSchema before touching DB. | Audit all 35+ tools and enforce schema + ownership + audit logging in policy gateway. |

---

## 2. Security Controls Checklist (Phase 1 Implementation Targets)

- [ ] Persistent `refresh_sessions` table with token hash, rotation chain, user-agent/IP metadata, revocation, reuse detection.
- [ ] Email verification token & password reset token lifecycle.
- [ ] In-memory + Redis-backed sliding-window rate limiter on `/auth/*` endpoints.
- [ ] Centralized `authorization.py` validating direct and FK-referenced entity ownership (`Task`, `Project`, `Goal`, `Milestone`, `Habit`, `CalendarEvent`, `WorkflowExecution`, `Conversation`, `Memory`, `InboxItem`).
- [ ] Fernet symmetric encryption helper for `UserIntegration.access_token` and `refresh_token`.
- [ ] Signed + expiring OAuth state (`itsdangerous` / HMAC-SHA256) + PKCE (`S256`) and validated redirect URI allowlist.
- [ ] AI Action Policy Gateway (`ai_policy.py`) enforcing tool authorization, parameter sanitization, rate limits, and prompt-injection delimiters.
- [ ] Production environment guardrails in `config.py` + `main.py` + `docker-compose.prod.yml`.
- [ ] Comprehensive `backend/tests/test_security_boundaries.py` covering cross-user isolation across all domains.
