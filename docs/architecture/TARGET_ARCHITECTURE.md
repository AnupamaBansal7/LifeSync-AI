# LifeSync AI 5.0 — Target System Architecture

## 1. Architectural Vision

LifeSync AI 5.0 operates as a **modular monolith** built around a unified personal intelligence loop:

> **Capture → Understand → Organize → Plan → Execute → Observe → Learn → Adapt**

Rather than isolated CRUD tabs or disconnected LLM chatbots, all modules share a single PostgreSQL data layer, an internal idempotent **Domain Event Bus**, a centralized **AI Action Policy Gateway**, a deterministic **Constraint-Aware Planner**, and a unified **Assistant & Shadow Execution** pipeline.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Layer"]
        Web["React 19 SPA (Router + TanStack Query + Semantic Design System)"]
        Desktop["Experimental Desktop Companion (Local Paired Agent)"]
    end

    subgraph Edge["API & Security Gateway (FastAPI /api/v1)"]
        Auth["Auth & Session Manager (In-Memory Access JWT + HttpOnly Refresh Rotation + Rate Limit)"]
        Ownership["Tenant Ownership & Authorization Guard"]
        Policy["AI Action Policy Gateway (Risk, Scope, Untrusted Data Framing)"]
    end

    subgraph Domain["Core Domain Services (Modular Monolith)"]
        Inbox["Universal Inbox & Classifier"]
        Prod["Productivity Domain (Projects, Goals, Milestones, Tasks, Habits, Focus)"]
        Planner["Constraint-Aware Deterministic Planner"]
        EventBus["Idempotent Domain Event & Outbox Service"]
        Reviews["Workload Intelligence & Weekly Review Service"]
        KG["Unified Context & Knowledge Graph Service"]
    end

    subgraph AI["AI & Execution Layer"]
        Sup["Unified Assistant Orchestrator (Context -> Plan -> Validate -> Execute -> Verify)"]
        Shadow["Shadow Execution Service (Dry-Run Diffs, Approvals, Rollback)"]
        Intake["Conversational Intake Architect"]
        RAG["Hybrid RAG & Embedding Service (Model-Versioned)"]
    end

    subgraph Async["Background & External Layer"]
        ARQ["ARQ Workers + Persistent Cron Scheduler"]
        PG[("PostgreSQL 16/18 + pgvector")]
        Redis[("Redis 7 (Cache, Rate Limit, ARQ Queue, Leases)")]
        Ext["Encrypted OAuth Connectors (Google Calendar, Gmail, Drive, Outlook, GitHub, Notion)"]
    end

    Web --> Auth
    Desktop --> Auth
    Auth --> Ownership --> Domain
    Ownership --> AI
    AI --> Policy --> Shadow --> Domain
    Domain --> EventBus --> PG
    EventBus --> Reviews
    EventBus --> ARQ
    ARQ --> Redis
    ARQ --> PG
    Domain --> PG
    RAG --> PG
    Ext --> Inbox
    Ext --> Planner
    Ext --> RAG
```

---

## 3. Core Flows

### 3.1 Authentication & Session Lifecycle
```mermaid
sequenceDiagram
    participant U as Browser Client
    participant API as FastAPI Auth
    participant DB as PostgreSQL (refresh_sessions)
    U->>API: POST /auth/login
    API->>DB: Verify bcrypt hash & rate limit, create hashed RefreshSession
    API-->>U: 200 OK { access_token (in-memory), user } + Set-Cookie: lifesync_refresh (HttpOnly, SameSite=Lax)
    U->>API: GET /tasks (Authorization: Bearer access_token)
    API-->>U: 401 Unauthorized (Expired)
    Note over U: Single-flight refresh lock prevents parallel refresh storms
    U->>API: POST /auth/refresh (Cookie + CSRF header)
    API->>DB: Verify token hash, revoke old family token, issue rotated RefreshSession
    API-->>U: 200 OK { access_token } + Set-Cookie: rotated refresh token
    U->>API: POST /auth/logout
    API->>DB: Revoke RefreshSession family
    API-->>U: Clear cookie + Clear TanStack Query cache
```

### 3.2 Domain Relationship & Event Propagation
```mermaid
erDiagram
    USERS ||--o{ INBOX_ITEMS : captures
    USERS ||--o{ GOALS : owns
    USERS ||--o{ PROJECTS : owns
    USERS ||--o{ TASKS : owns
    USERS ||--o{ HABITS : tracks
    USERS ||--o{ CALENDAR_EVENTS : schedules
    USERS ||--o{ FOCUS_SESSIONS : logs
    USERS ||--o{ WEEKLY_REVIEWS : reflects
    PROJECTS ||--o{ GOALS : aligns
    GOALS ||--o{ MILESTONES : decomposes
    PROJECTS ||--o{ TASKS : contains
    GOALS ||--o{ TASKS : advances
    GOALS ||--o{ HABITS : supported_by
    TASKS ||--o{ TASKS : subtasks_and_dependencies
    TASKS ||--o{ CALENDAR_EVENTS : time_blocked_as
    TASKS ||--o{ FOCUS_SESSIONS : worked_in
    HABITS ||--o{ HABIT_LOGS : recorded_in
    INBOX_ITEMS ||--o| TASKS : converts_to
```

### 3.3 AI Orchestration & Approval Flow
```mermaid
flowchart LR
    Input["User Query / Voice / Page Context"] --> Ctx["Unified Context Builder (Profile, TZ, Hours, Entities, RAG with Untrusted Delimiters)"]
    Ctx --> Plan["Intent & Structured Action Planner (LLM or Deterministic Intake)"]
    Plan --> Gate["AI Action Policy Gateway (Role Scope + Entity Ownership + Tool Args Schema)"]
    Gate --> Risk{Risk & Reversibility}
    Risk -->|Read-Only| ExecRead["Execute Read Tool"]
    Risk -->|Mutating / Sensitive| Sim["ShadowExecutionService.simulate_plan() -> Before/After Diff"]
    Sim --> UserApp["User Reviews / Edits / Approves in UI"]
    UserApp --> ExecWrite["Execute Verified Mutation + Emit Domain Event + Audit Log"]
    ExecWrite --> Reconcile["Update UI Queries + Optional Rollback Handle"]
```
