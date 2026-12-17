from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.ai_system import KnowledgeDocument, Memory
from app.models.productivity import Goal, Project, Task
from app.models.user import User


router = APIRouter(prefix="/projects", tags=["Project Workspaces & Knowledge Brain"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    role_context: str = Field(default="professional")
    target_date: Optional[date] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    role_context: Optional[str] = None
    status: Optional[str] = None
    target_date: Optional[date] = None


class ProjectNoteCreate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    note: Optional[str] = None  # Compatibility field
    tags: List[str] = Field(default_factory=list)


class ProjectDecisionCreate(BaseModel):
    decision: str
    rationale: str
    options_considered: List[str] = Field(default_factory=list)
    impact: str = "medium"


class ProjectOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    description: Optional[str]
    role_context: str
    status: str
    target_date: Optional[date]
    notes: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProjectDetailOut(ProjectOut):
    tasks_count: int = 0
    completed_tasks_count: int = 0
    goals_count: int = 0
    documents_count: int = 0
    progress_percent: float = 0.0


@router.get("", response_model=List[ProjectDetailOut])
async def list_projects(
    role: Optional[str] = None,
    role_context: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all project workspaces for the authenticated user with aggregated task/goal/doc counts."""
    effective_role = role_context or role
    stmt = select(Project).where(Project.user_id == current_user.id)
    if effective_role and effective_role != "all":
        stmt = stmt.where(Project.role_context == effective_role)
    res = await db.execute(stmt.order_by(Project.created_at.desc()))
    projects = res.scalars().all()
    if not projects:
        return []

    p_ids = [p.id for p in projects]
    task_rows = (
        await db.execute(
            select(Task.project_id, Task.status, func.count(Task.id))
            .where(Task.user_id == current_user.id, Task.project_id.in_(p_ids))
            .group_by(Task.project_id, Task.status)
        )
    ).all()
    task_total_map: Dict[uuid.UUID, int] = {}
    task_done_map: Dict[uuid.UUID, int] = {}
    for pid, st, cnt in task_rows:
        task_total_map[pid] = task_total_map.get(pid, 0) + cnt
        if st == "completed":
            task_done_map[pid] = task_done_map.get(pid, 0) + cnt

    goal_rows = (
        await db.execute(
            select(Goal.project_id, func.count(Goal.id))
            .where(Goal.user_id == current_user.id, Goal.project_id.in_(p_ids))
            .group_by(Goal.project_id)
        )
    ).all()
    goal_map = dict(goal_rows)

    doc_rows = (
        await db.execute(
            select(KnowledgeDocument.project_id, func.count(KnowledgeDocument.id))
            .where(KnowledgeDocument.user_id == current_user.id, KnowledgeDocument.project_id.in_(p_ids))
            .group_by(KnowledgeDocument.project_id)
        )
    ).all()
    doc_map = dict(doc_rows)

    detailed = []
    for p in projects:
        total_t = task_total_map.get(p.id, 0)
        done_t = task_done_map.get(p.id, 0)
        detail = ProjectDetailOut.model_validate(p)
        detail.tasks_count = total_t
        detail.completed_tasks_count = done_t
        detail.goals_count = goal_map.get(p.id, 0)
        detail.documents_count = doc_map.get(p.id, 0)
        detail.progress_percent = round((done_t / total_t) * 100.0, 1) if total_t > 0 else 0.0
        detailed.append(detail)

    return detailed


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new dedicated project workspace."""
    project = Project(
        user_id=current_user.id,
        name=payload.name,
        description=payload.description,
        role_context=payload.role_context,
        target_date=payload.target_date,
        status="active",
        notes=[],
        decisions=[],
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


@router.get("/{project_id}/workspace", response_model=Dict[str, Any])
async def get_project_workspace(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Unified Project Workspace view combining tasks, Kanban breakdown, goals, blockers, docs, and activity."""
    from sqlalchemy.orm import selectinload
    from app.models.focus import DomainEvent, FocusSession

    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    tasks = list(
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project.id, Task.user_id == current_user.id, Task.is_archived.is_(False))
                .order_by(Task.priority.desc(), Task.created_at.desc())
            )
        ).scalars().all()
    )
    incomplete_ids = {t.id for t in tasks if t.status in ("todo", "in_progress", "blocked")}
    goals = list(
        (
            await db.execute(
                select(Goal)
                .where(Goal.project_id == project.id, Goal.user_id == current_user.id)
                .options(selectinload(Goal.milestones))
            )
        ).scalars().all()
    )
    docs = list(
        (
            await db.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.project_id == project.id, KnowledgeDocument.user_id == current_user.id)
                .order_by(KnowledgeDocument.created_at.desc())
            )
        ).scalars().all()
    )
    focus_sessions = list(
        (
            await db.execute(
                select(FocusSession)
                .where(FocusSession.project_id == project.id, FocusSession.user_id == current_user.id)
                .order_by(FocusSession.started_at.desc())
                .limit(20)
            )
        ).scalars().all()
    )
    events = list(
        (
            await db.execute(
                select(DomainEvent)
                .where(DomainEvent.user_id == current_user.id, DomainEvent.entity_id == project.id)
                .order_by(DomainEvent.created_at.desc())
                .limit(15)
            )
        ).scalars().all()
    )

    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    progress_percent = round((completed_tasks / len(tasks)) * 100.0, 1) if tasks else 0.0
    blockers = [
        {"id": str(t.id), "title": t.title, "status": t.status, "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None}
        for t in tasks
        if t.status == "blocked" or (t.depends_on_id and t.depends_on_id in incomplete_ids)
    ]

    return {
        "project": ProjectDetailOut(
            **ProjectOut.model_validate(project).model_dump(),
            tasks_count=len(tasks),
            completed_tasks_count=completed_tasks,
            goals_count=len(goals),
            documents_count=len(docs),
            progress_percent=progress_percent,
        ).model_dump(mode="json"),
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "estimated_minutes": t.estimated_minutes,
                "actual_minutes": t.actual_minutes,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None,
                "goal_id": str(t.goal_id) if t.goal_id else None,
            }
            for t in tasks
        ],
        "goals": [
            {
                "id": str(g.id),
                "title": g.title,
                "progress_percent": g.progress_percent,
                "status": g.status,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "milestones": [
                    {
                        "id": str(m.id),
                        "title": m.title,
                        "is_completed": m.is_completed,
                        "target_date": m.target_date.isoformat() if m.target_date else None,
                    }
                    for m in g.milestones
                ],
            }
            for g in goals
        ],
        "blockers": blockers,
        "documents": [
            {
                "id": str(d.id),
                "title": d.title,
                "content": d.content[:400],
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "focus_minutes_total": sum(max(0, round(fs.elapsed_seconds / 60)) for fs in focus_sessions),
        "activity": [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "payload": ev.payload,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }


@router.get("/{project_id}", response_model=ProjectDetailOut)
async def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get project details with linked tasks, decisions, notes, and documents."""
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    res_t = await db.execute(select(Task).where(Task.project_id == project.id))
    t_count = len(res_t.scalars().all())

    res_g = await db.execute(select(Goal).where(Goal.project_id == project.id))
    g_count = len(res_g.scalars().all())

    res_d = await db.execute(select(KnowledgeDocument).where(KnowledgeDocument.project_id == project.id))
    d_count = len(res_d.scalars().all())

    detail = ProjectDetailOut.model_validate(project)
    detail.tasks_count = t_count
    detail.goals_count = g_count
    detail.documents_count = d_count
    return detail


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update project status or metadata."""
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    changes = payload.model_dump(exclude_unset=True)
    for field, val in changes.items():
        setattr(project, field, val)

    await db.commit()
    await db.refresh(project)
    return project


@router.get("/{project_id}/workspace", response_model=Dict[str, Any])
async def get_project_workspace(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Unified Project Workspace view combining tasks, Kanban breakdown, goals, blockers, docs, and activity."""
    from sqlalchemy.orm import selectinload
    from app.models.focus import DomainEvent, FocusSession

    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    tasks = list(
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project.id, Task.user_id == current_user.id, Task.is_archived.is_(False))
                .order_by(Task.priority.desc(), Task.created_at.desc())
            )
        ).scalars().all()
    )
    incomplete_ids = {t.id for t in tasks if t.status in ("todo", "in_progress", "blocked")}
    goals = list(
        (
            await db.execute(
                select(Goal)
                .where(Goal.project_id == project.id, Goal.user_id == current_user.id)
                .options(selectinload(Goal.milestones))
            )
        ).scalars().all()
    )
    docs = list(
        (
            await db.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.project_id == project.id, KnowledgeDocument.user_id == current_user.id)
                .order_by(KnowledgeDocument.created_at.desc())
            )
        ).scalars().all()
    )
    focus_sessions = list(
        (
            await db.execute(
                select(FocusSession)
                .where(FocusSession.project_id == project.id, FocusSession.user_id == current_user.id)
                .order_by(FocusSession.started_at.desc())
                .limit(20)
            )
        ).scalars().all()
    )
    events = list(
        (
            await db.execute(
                select(DomainEvent)
                .where(DomainEvent.user_id == current_user.id, DomainEvent.entity_id == project.id)
                .order_by(DomainEvent.created_at.desc())
                .limit(15)
            )
        ).scalars().all()
    )

    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    progress_percent = round((completed_tasks / len(tasks)) * 100.0, 1) if tasks else 0.0
    blockers = [
        {"id": str(t.id), "title": t.title, "status": t.status, "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None}
        for t in tasks
        if t.status == "blocked" or (t.depends_on_id and t.depends_on_id in incomplete_ids)
    ]

    return {
        "project": ProjectDetailOut(
            **ProjectOut.model_validate(project).model_dump(),
            tasks_count=len(tasks),
            completed_tasks_count=completed_tasks,
            goals_count=len(goals),
            documents_count=len(docs),
            progress_percent=progress_percent,
        ).model_dump(mode="json"),
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "estimated_minutes": t.estimated_minutes,
                "actual_minutes": t.actual_minutes,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None,
                "goal_id": str(t.goal_id) if t.goal_id else None,
            }
            for t in tasks
        ],
        "goals": [
            {
                "id": str(g.id),
                "title": g.title,
                "progress_percent": g.progress_percent,
                "status": g.status,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "milestones": [
                    {
                        "id": str(m.id),
                        "title": m.title,
                        "is_completed": m.is_completed,
                        "target_date": m.target_date.isoformat() if m.target_date else None,
                    }
                    for m in g.milestones
                ],
            }
            for g in goals
        ],
        "blockers": blockers,
        "documents": [
            {
                "id": str(d.id),
                "title": d.title,
                "content": d.content[:400],
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "focus_minutes_total": sum(max(0, round(fs.elapsed_seconds / 60)) for fs in focus_sessions),
        "activity": [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "payload": ev.payload,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }


@router.post("/{project_id}/notes", response_model=ProjectOut)
async def add_project_note(
    project_id: uuid.UUID,
    payload: ProjectNoteCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Add a structured markdown note to the project workspace."""
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    body = (payload.content or payload.note or "").strip()
    if not body:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Note content is required.")

    note_entry = {
        "id": uuid.uuid4().hex[:12],
        "title": (payload.title or "Workspace Note").strip(),
        "content": body,
        "tags": payload.tags,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    project.notes = list(project.notes) + [note_entry]

    await db.commit()
    await db.refresh(project)
    return project


@router.get("/{project_id}/workspace", response_model=Dict[str, Any])
async def get_project_workspace(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Unified Project Workspace view combining tasks, Kanban breakdown, goals, blockers, docs, and activity."""
    from sqlalchemy.orm import selectinload
    from app.models.focus import DomainEvent, FocusSession

    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    tasks = list(
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project.id, Task.user_id == current_user.id, Task.is_archived.is_(False))
                .order_by(Task.priority.desc(), Task.created_at.desc())
            )
        ).scalars().all()
    )
    incomplete_ids = {t.id for t in tasks if t.status in ("todo", "in_progress", "blocked")}
    goals = list(
        (
            await db.execute(
                select(Goal)
                .where(Goal.project_id == project.id, Goal.user_id == current_user.id)
                .options(selectinload(Goal.milestones))
            )
        ).scalars().all()
    )
    docs = list(
        (
            await db.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.project_id == project.id, KnowledgeDocument.user_id == current_user.id)
                .order_by(KnowledgeDocument.created_at.desc())
            )
        ).scalars().all()
    )
    focus_sessions = list(
        (
            await db.execute(
                select(FocusSession)
                .where(FocusSession.project_id == project.id, FocusSession.user_id == current_user.id)
                .order_by(FocusSession.started_at.desc())
                .limit(20)
            )
        ).scalars().all()
    )
    events = list(
        (
            await db.execute(
                select(DomainEvent)
                .where(DomainEvent.user_id == current_user.id, DomainEvent.entity_id == project.id)
                .order_by(DomainEvent.created_at.desc())
                .limit(15)
            )
        ).scalars().all()
    )

    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    progress_percent = round((completed_tasks / len(tasks)) * 100.0, 1) if tasks else 0.0
    blockers = [
        {"id": str(t.id), "title": t.title, "status": t.status, "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None}
        for t in tasks
        if t.status == "blocked" or (t.depends_on_id and t.depends_on_id in incomplete_ids)
    ]

    return {
        "project": ProjectDetailOut(
            **ProjectOut.model_validate(project).model_dump(),
            tasks_count=len(tasks),
            completed_tasks_count=completed_tasks,
            goals_count=len(goals),
            documents_count=len(docs),
            progress_percent=progress_percent,
        ).model_dump(mode="json"),
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "estimated_minutes": t.estimated_minutes,
                "actual_minutes": t.actual_minutes,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None,
                "goal_id": str(t.goal_id) if t.goal_id else None,
            }
            for t in tasks
        ],
        "goals": [
            {
                "id": str(g.id),
                "title": g.title,
                "progress_percent": g.progress_percent,
                "status": g.status,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "milestones": [
                    {
                        "id": str(m.id),
                        "title": m.title,
                        "is_completed": m.is_completed,
                        "target_date": m.target_date.isoformat() if m.target_date else None,
                    }
                    for m in g.milestones
                ],
            }
            for g in goals
        ],
        "blockers": blockers,
        "documents": [
            {
                "id": str(d.id),
                "title": d.title,
                "content": d.content[:400],
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "focus_minutes_total": sum(max(0, round(fs.elapsed_seconds / 60)) for fs in focus_sessions),
        "activity": [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "payload": ev.payload,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }


@router.post("/{project_id}/decisions", response_model=ProjectOut)
async def log_project_decision(
    project_id: uuid.UUID,
    payload: ProjectDecisionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Record an architectural or strategic decision for future AI context."""
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    decision_entry = {
        "id": uuid.uuid4().hex[:12],
        "decision": payload.decision,
        "rationale": payload.rationale,
        "options_considered": payload.options_considered,
        "impact": payload.impact,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    project.decisions = list(project.decisions) + [decision_entry]

    await db.commit()
    await db.refresh(project)
    return project


@router.get("/{project_id}/workspace", response_model=Dict[str, Any])
async def get_project_workspace(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Unified Project Workspace view combining tasks, Kanban breakdown, goals, blockers, docs, and activity."""
    from sqlalchemy.orm import selectinload
    from app.models.focus import DomainEvent, FocusSession

    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    tasks = list(
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project.id, Task.user_id == current_user.id, Task.is_archived.is_(False))
                .order_by(Task.priority.desc(), Task.created_at.desc())
            )
        ).scalars().all()
    )
    incomplete_ids = {t.id for t in tasks if t.status in ("todo", "in_progress", "blocked")}
    goals = list(
        (
            await db.execute(
                select(Goal)
                .where(Goal.project_id == project.id, Goal.user_id == current_user.id)
                .options(selectinload(Goal.milestones))
            )
        ).scalars().all()
    )
    docs = list(
        (
            await db.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.project_id == project.id, KnowledgeDocument.user_id == current_user.id)
                .order_by(KnowledgeDocument.created_at.desc())
            )
        ).scalars().all()
    )
    focus_sessions = list(
        (
            await db.execute(
                select(FocusSession)
                .where(FocusSession.project_id == project.id, FocusSession.user_id == current_user.id)
                .order_by(FocusSession.started_at.desc())
                .limit(20)
            )
        ).scalars().all()
    )
    events = list(
        (
            await db.execute(
                select(DomainEvent)
                .where(DomainEvent.user_id == current_user.id, DomainEvent.entity_id == project.id)
                .order_by(DomainEvent.created_at.desc())
                .limit(15)
            )
        ).scalars().all()
    )

    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    progress_percent = round((completed_tasks / len(tasks)) * 100.0, 1) if tasks else 0.0
    blockers = [
        {"id": str(t.id), "title": t.title, "status": t.status, "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None}
        for t in tasks
        if t.status == "blocked" or (t.depends_on_id and t.depends_on_id in incomplete_ids)
    ]

    return {
        "project": ProjectDetailOut(
            **ProjectOut.model_validate(project).model_dump(),
            tasks_count=len(tasks),
            completed_tasks_count=completed_tasks,
            goals_count=len(goals),
            documents_count=len(docs),
            progress_percent=progress_percent,
        ).model_dump(mode="json"),
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "estimated_minutes": t.estimated_minutes,
                "actual_minutes": t.actual_minutes,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "depends_on_id": str(t.depends_on_id) if t.depends_on_id else None,
                "goal_id": str(t.goal_id) if t.goal_id else None,
            }
            for t in tasks
        ],
        "goals": [
            {
                "id": str(g.id),
                "title": g.title,
                "progress_percent": g.progress_percent,
                "status": g.status,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "milestones": [
                    {
                        "id": str(m.id),
                        "title": m.title,
                        "is_completed": m.is_completed,
                        "target_date": m.target_date.isoformat() if m.target_date else None,
                    }
                    for m in g.milestones
                ],
            }
            for g in goals
        ],
        "blockers": blockers,
        "documents": [
            {
                "id": str(d.id),
                "title": d.title,
                "content": d.content[:400],
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "focus_minutes_total": sum(max(0, round(fs.elapsed_seconds / 60)) for fs in focus_sessions),
        "activity": [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "payload": ev.payload,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }
