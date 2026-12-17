import React, { useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Calendar,
  CheckCircle2,
  ChevronRight,
  Clock,
  Compass,
  Flame,
  Gauge,
  Globe,
  Layers,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Target,
  Trash2,
  XCircle,
} from 'lucide-react';
import type { AICoreStatus, DashboardSummary } from '../../types';
import { Badge, Button, Card, EmptyState, SkeletonBlock } from '../ui/Primitives';

interface DashboardProps {
  summary: DashboardSummary | null;
  activeRole: string;
  onSelectRole: (role: string) => void;
  availableRoles: string[];
  onToggleTask: (taskId: string, currentStatus: string) => void;
  onLogHabit: (habitId: string, completed?: boolean) => void | Promise<void>;
  onApproveAction: (approvalId: string, decision: 'approved' | 'rejected') => void | Promise<void>;
  onApproveTransactionPlan?: (planId: string, decision: 'approve' | 'reject') => void | Promise<void>;
  onDeleteEvent?: (eventId: string) => void | Promise<void>;
  onQuickCapture?: () => void;
  onNavigateTab: (tab: any) => void;
  onReprioritize?: () => void;
  aiCoreStatus: AICoreStatus;
}

const formatTimeRange = (startIso: string, endIso: string) => {
  try {
    const start = new Date(startIso);
    const end = new Date(endIso);
    const fmt = (d: Date) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return `${fmt(start)} – ${fmt(end)}`;
  } catch {
    return 'Scheduled';
  }
};

export const PersonalizedDashboard: React.FC<DashboardProps> = ({
  summary,
  activeRole,
  onSelectRole,
  availableRoles,
  onToggleTask,
  onLogHabit,
  onApproveAction,
  onApproveTransactionPlan,
  onDeleteEvent,
  onQuickCapture,
  onNavigateTab,
  onReprioritize,
  aiCoreStatus,
}) => {
  const [busyId, setBusyId] = useState<string | null>(null);

  if (!summary) {
    return (
      <div className="space-y-6 pb-12" aria-label="Loading Today workspace">
        <SkeletonBlock className="h-32 w-full" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-6">
            <SkeletonBlock className="h-56 w-full" />
            <SkeletonBlock className="h-56 w-full" />
          </div>
          <div className="space-y-6">
            <SkeletonBlock className="h-44 w-full" />
            <SkeletonBlock className="h-44 w-full" />
          </div>
        </div>
      </div>
    );
  }

  const cap = summary.workload_capacity;
  const briefing = summary.daily_briefing;
  const timeline = summary.timeline_items || [];
  const attention = summary.attention_items || [];
  const actionCenter = summary.action_center || {
    pending_transaction_plans: [],
    pending_approvals: [],
    failed_workflows: [],
  };

  const pendingActionCount =
    actionCenter.pending_transaction_plans.length +
    actionCenter.pending_approvals.length +
    actionCenter.failed_workflows.length;

  const handlePlanDecision = async (planId: string, decision: 'approve' | 'reject') => {
    if (!onApproveTransactionPlan) return;
    setBusyId(planId);
    try {
      await onApproveTransactionPlan(planId, decision);
    } finally {
      setBusyId(null);
    }
  };

  const handleApprovalDecision = async (approvalId: string, decision: 'approved' | 'rejected') => {
    setBusyId(approvalId);
    try {
      await onApproveAction(approvalId, decision);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6 pb-12">
      {/* ========================================================= */}
      {/* 1. PERSONALIZED ACTIONABLE HEADER & CONTEXT BAR           */}
      {/* ========================================================= */}
      <Card className="p-6">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-5">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--fg-muted)]">
              <Badge tone="primary">
                <Sparkles className="w-3 h-3 mr-1" /> Today
              </Badge>
              {summary.local_date_label && <span>{summary.local_date_label}</span>}
              {summary.user_timezone && (
                <span className="inline-flex items-center gap-1 font-mono text-[11px]">
                  <Globe className="w-3 h-3" /> {summary.user_timezone}
                </span>
              )}
              <span className="inline-flex items-center gap-1 font-mono text-[11px]">
                <Bot className="w-3 h-3" /> AI: {aiCoreStatus.replace('_', ' ')}
              </span>
            </div>

            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-[var(--fg)]">
              {summary.greeting}
            </h1>

            <p className="text-sm text-[var(--fg-muted)] max-w-2xl leading-relaxed">
              {briefing?.summary || summary.role_highlights?.focus_recommendation}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => (onQuickCapture ? onQuickCapture() : onNavigateTab('inbox'))}
            >
              <Plus className="w-3.5 h-3.5 mr-1.5" /> Quick Capture
            </Button>
            <Button variant="primary" size="sm" onClick={() => onNavigateTab('assistant')}>
              <Bot className="w-3.5 h-3.5 mr-1.5" /> Ask Assistant
            </Button>
            {onReprioritize && (
              <Button variant="ghost" size="sm" onClick={onReprioritize}>
                <RefreshCw className="w-3.5 h-3.5 mr-1.5" /> Plan My Day
              </Button>
            )}
          </div>
        </div>

        {/* Life Context Filter + Summary Strip */}
        <div className="mt-5 pt-4 border-t border-[var(--border)] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            <button
              type="button"
              onClick={() => onSelectRole('all')}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap transition cursor-pointer flex items-center gap-1.5 ${
                activeRole === 'all'
                  ? 'bg-indigo-600 text-white'
                  : 'bg-[var(--surface-elevated)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
              }`}
            >
              <Compass className="w-3.5 h-3.5" /> All Contexts
            </button>
            {availableRoles.map((role) => (
              <button
                key={role}
                type="button"
                onClick={() => onSelectRole(role)}
                className={`px-3 py-1.5 rounded-xl text-xs font-medium capitalize whitespace-nowrap transition cursor-pointer ${
                  activeRole === role
                    ? 'bg-indigo-600 text-white'
                    : 'bg-[var(--surface-elevated)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
                }`}
              >
                {role}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs">
            <div className="px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)]">
              <span className="text-[var(--fg-muted)]">Open tasks: </span>
              <strong className="font-mono text-[var(--fg)]">{summary.metrics.pending_tasks}</strong>
              {summary.metrics.overdue_tasks > 0 && (
                <span className="ml-1.5 text-rose-400 font-medium">
                  ({summary.metrics.overdue_tasks} overdue)
                </span>
              )}
            </div>
            <div className="px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)]">
              <span className="text-[var(--fg-muted)]">Habits: </span>
              <strong className="font-mono text-[var(--fg)]">
                {summary.metrics.completed_habits_today}/{summary.metrics.active_habits}
              </strong>
            </div>
            <div
              className="px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)]"
              title={summary.productivity_breakdown?.formula_note}
            >
              <span className="text-[var(--fg-muted)]">Execution: </span>
              <strong className="font-mono text-[var(--fg)]">
                {summary.productivity_breakdown?.has_data === false ? '—' : `${summary.productivity_score}%`}
              </strong>
            </div>
          </div>
        </div>
      </Card>

      {/* ========================================================= */}
      {/* MAIN 2-COLUMN WORKSPACE GRID                              */}
      {/* ========================================================= */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* LEFT COLUMN (2/3 width) */}
        <div className="lg:col-span-2 space-y-6">
          {/* 2. TODAY'S RANKED PRIORITIES (EXPLAINABLE) */}
          <Card>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-indigo-400" />
                <h2 className="text-sm font-semibold text-[var(--fg)]">Today&apos;s Priorities</h2>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab('tasks')}
                className="text-xs text-indigo-400 hover:text-indigo-300 font-medium inline-flex items-center gap-1 cursor-pointer"
              >
                All tasks <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {summary.today_priorities.length === 0 ? (
              <EmptyState
                title="No pending priorities right now"
                description="Capture a commitment in Inbox or add a task to populate your ranked priority queue."
                action={
                  <Button size="sm" onClick={() => onNavigateTab('tasks')}>
                    Add Task
                  </Button>
                }
              />
            ) : (
              <div className="space-y-2.5">
                {summary.today_priorities.map((task) => {
                  const isDone = task.status === 'completed';
                  return (
                    <div
                      key={task.id}
                      className="p-3.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] flex items-start justify-between gap-3"
                    >
                      <div className="flex items-start gap-3 min-w-0">
                        <button
                          type="button"
                          onClick={() => onToggleTask(task.id, task.status)}
                          aria-label={`Toggle completion for ${task.title}`}
                          className={`mt-0.5 w-5 h-5 rounded-md border flex items-center justify-center shrink-0 transition cursor-pointer ${
                            isDone
                              ? 'bg-emerald-500 border-emerald-500 text-white'
                              : 'border-[var(--border)] hover:border-indigo-400'
                          }`}
                        >
                          {isDone && <CheckCircle2 className="w-3.5 h-3.5" />}
                        </button>
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`text-sm font-medium ${
                                isDone ? 'line-through text-[var(--fg-muted)]' : 'text-[var(--fg)]'
                              }`}
                            >
                              {task.title}
                            </span>
                            {task.is_blocked && <Badge tone="warning">Blocked</Badge>}
                          </div>

                          {/* Explainable Priority Reasons */}
                          {task.priority_reasons && task.priority_reasons.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {task.priority_reasons.slice(0, 3).map((reason, idx) => (
                                <span
                                  key={idx}
                                  className="text-[11px] px-2 py-0.5 rounded-md bg-[var(--surface)] border border-[var(--border)] text-[var(--fg-muted)]"
                                >
                                  {reason}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-[11px] font-mono text-[var(--fg-muted)]">
                          {task.estimated_minutes}m
                        </span>
                        <Badge
                          tone={
                            task.priority === 'urgent'
                              ? 'danger'
                              : task.priority === 'high'
                              ? 'warning'
                              : 'neutral'
                          }
                        >
                          {task.priority}
                        </Badge>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* 3. INTERACTIVE DAILY TIMELINE */}
          <Card>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <Calendar className="w-4 h-4 text-indigo-400" />
                <h2 className="text-sm font-semibold text-[var(--fg)]">Daily Timeline</h2>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab('calendar')}
                className="text-xs text-indigo-400 hover:text-indigo-300 font-medium inline-flex items-center gap-1 cursor-pointer"
              >
                Open Planner <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {timeline.length === 0 && (!summary.daily_plan?.blocks || summary.daily_plan.blocks.length === 0) ? (
              <EmptyState
                title="No calendar blocks scheduled today"
                description="Time-block your focus sessions in Planner or ask the Assistant to build a schedule around your priorities."
                action={
                  <Button variant="secondary" size="sm" onClick={() => onNavigateTab('calendar')}>
                    Open Planner
                  </Button>
                }
              />
            ) : (
              <div className="space-y-2.5">
                {timeline.map((item) => (
                  <div
                    key={item.id}
                    className={`p-3 rounded-xl border flex items-center justify-between gap-3 ${
                      item.has_conflict
                        ? 'bg-rose-500/10 border-rose-500/40'
                        : 'bg-[var(--surface-elevated)] border-[var(--border)]'
                    }`}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <Clock className="w-4 h-4 text-indigo-400 shrink-0" />
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium text-[var(--fg)] truncate">{item.title}</span>
                          {item.is_locked && (
                            <span title="Locked commitment">
                              <Lock className="w-3 h-3 text-[var(--fg-muted)]" />
                            </span>
                          )}
                          {item.has_conflict && <Badge tone="danger">Overlap</Badge>}
                        </div>
                        <div className="text-xs font-mono text-[var(--fg-muted)]">
                          {formatTimeRange(item.start_time, item.end_time)} · {item.event_type}
                        </div>
                      </div>
                    </div>

                    {item.editable && onDeleteEvent && (
                      <button
                        type="button"
                        onClick={() => onDeleteEvent(item.id)}
                        title="Remove schedule block"
                        className="p-1.5 rounded-lg text-[var(--fg-muted)] hover:text-rose-400 hover:bg-rose-500/10 transition cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                ))}

                {timeline.length === 0 &&
                  summary.daily_plan?.blocks?.map((blk, i) => (
                    <div
                      key={i}
                      className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] flex items-center justify-between text-xs"
                    >
                      <span className="font-mono text-indigo-400">{blk.time}</span>
                      <span className="font-medium text-[var(--fg)] flex-1 mx-3 truncate">{blk.title}</span>
                      <Badge>{blk.role}</Badge>
                    </div>
                  ))}
              </div>
            )}
          </Card>

          {/* 4. GROUNDED DAILY BRIEFING HIGHLIGHTS & RECOMMENDATIONS */}
          {briefing && (
            <Card>
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <Layers className="w-4 h-4 text-indigo-400" />
                  <h2 className="text-sm font-semibold text-[var(--fg)]">Grounded Daily Briefing</h2>
                </div>
                <Badge tone="neutral">
                  {briefing.source === 'persisted_plan' ? 'Saved Daily Plan' : 'Live Context'}
                </Badge>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="space-y-2">
                  <div className="font-semibold text-[var(--fg-muted)] uppercase tracking-wider text-[11px]">
                    Current Snapshot
                  </div>
                  <ul className="space-y-1.5 text-[var(--fg)]">
                    {briefing.highlights.map((h, i) => (
                      <li key={i} className="flex items-start gap-2">
                        <span className="text-indigo-400">•</span>
                        <span>{h}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className="space-y-2">
                  <div className="font-semibold text-[var(--fg-muted)] uppercase tracking-wider text-[11px]">
                    Recommended Actions
                  </div>
                  <ul className="space-y-1.5 text-[var(--fg)]">
                    {briefing.recommendations.map((rec, i) => (
                      <li key={i} className="flex items-start gap-2">
                        <span className="text-emerald-400">→</span>
                        <span>{rec}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </Card>
          )}
        </div>

        {/* RIGHT COLUMN (1/3 width) */}
        <div className="space-y-6">
          {/* 5. WORKLOAD CAPACITY */}
          {cap && (
            <Card>
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <Gauge className="w-4 h-4 text-indigo-400" />
                  <h2 className="text-sm font-semibold text-[var(--fg)]">Workload Capacity</h2>
                </div>
                <Badge tone={cap.is_overcommitted ? 'danger' : 'success'}>
                  {cap.utilization_percent}%
                </Badge>
              </div>

              <div className="w-full h-2 rounded-full bg-[var(--surface-elevated)] overflow-hidden mb-3">
                <div
                  className={`h-full rounded-full transition-all ${
                    cap.is_overcommitted ? 'bg-rose-500' : 'bg-indigo-500'
                  }`}
                  style={{ width: `${Math.min(100, cap.utilization_percent)}%` }}
                />
              </div>

              <div className="space-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-[var(--fg-muted)]">
                    Workday ({cap.work_hours_start}–{cap.work_hours_end})
                  </span>
                  <span className="font-mono text-[var(--fg)]">{cap.workday_minutes}m</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--fg-muted)]">Scheduled events</span>
                  <span className="font-mono text-[var(--fg)]">{cap.scheduled_event_minutes}m</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--fg-muted)]">Queued task effort</span>
                  <span className="font-mono text-[var(--fg)]">{cap.estimated_task_minutes}m</span>
                </div>
                <div className="flex justify-between pt-1.5 border-t border-[var(--border)] font-medium">
                  <span className={cap.is_overcommitted ? 'text-rose-400' : 'text-emerald-400'}>
                    {cap.is_overcommitted ? 'Overcommitted by' : 'Remaining capacity'}
                  </span>
                  <span className={`font-mono ${cap.is_overcommitted ? 'text-rose-400' : 'text-emerald-400'}`}>
                    {cap.is_overcommitted ? cap.overcommitment_minutes : cap.remaining_capacity_minutes}m
                  </span>
                </div>
              </div>
            </Card>
          )}

          {/* 6. HABIT CHECK-INS (WITH UNDO) */}
          <Card>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <Flame className="w-4 h-4 text-amber-400" />
                <h2 className="text-sm font-semibold text-[var(--fg)]">Habit Check-ins</h2>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab('habits')}
                className="text-xs text-indigo-400 hover:text-indigo-300 font-medium cursor-pointer"
              >
                Manage
              </button>
            </div>

            {summary.habits.length === 0 ? (
              <div className="text-xs text-[var(--fg-muted)] py-3">
                No active habits configured yet.
              </div>
            ) : (
              <div className="space-y-2">
                {summary.habits.slice(0, 6).map((habit) => (
                  <div
                    key={habit.id}
                    className="flex items-center justify-between p-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs"
                  >
                    <button
                      type="button"
                      onClick={() => onLogHabit(habit.id, !habit.completed_today)}
                      title={habit.completed_today ? 'Undo today check-in' : 'Mark habit completed today'}
                      className="flex items-center gap-2.5 min-w-0 text-left cursor-pointer"
                    >
                      <span
                        className={`w-5 h-5 rounded-md border flex items-center justify-center shrink-0 transition ${
                          habit.completed_today
                            ? 'bg-emerald-500 border-emerald-500 text-white'
                            : 'border-[var(--border)] text-transparent hover:border-amber-400'
                        }`}
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                      </span>
                      <span
                        className={`truncate font-medium ${
                          habit.completed_today ? 'text-[var(--fg-muted)] line-through' : 'text-[var(--fg)]'
                        }`}
                      >
                        {habit.title}
                      </span>
                    </button>
                    <span className="font-mono text-amber-400 font-semibold shrink-0 ml-2">
                      {habit.current_streak}d
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* 7. GOAL & PROJECT ATTENTION */}
          <Card>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <Target className="w-4 h-4 text-emerald-400" />
                <h2 className="text-sm font-semibold text-[var(--fg)]">Goals &amp; Attention</h2>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab('goals')}
                className="text-xs text-indigo-400 hover:text-indigo-300 font-medium cursor-pointer"
              >
                All goals
              </button>
            </div>

            {attention.length > 0 && (
              <div className="space-y-2 mb-3">
                {attention.slice(0, 3).map((att, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => onNavigateTab(att.route)}
                    className="w-full text-left p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs hover:bg-amber-500/15 transition cursor-pointer"
                  >
                    <div className="flex items-center gap-1.5 font-semibold text-amber-400">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                      <span className="truncate">{att.title}</span>
                    </div>
                    <div className="text-[11px] text-[var(--fg-muted)] mt-0.5">{att.reason}</div>
                  </button>
                ))}
              </div>
            )}

            {summary.goals.length === 0 ? (
              <div className="text-xs text-[var(--fg-muted)] py-2">No active goals yet.</div>
            ) : (
              <div className="space-y-2.5">
                {summary.goals.slice(0, 3).map((goal) => (
                  <div key={goal.id} className="space-y-1">
                    <div className="flex justify-between text-xs">
                      <span className="font-medium text-[var(--fg)] truncate">{goal.title}</span>
                      <span className="font-mono text-[var(--fg-muted)]">{goal.progress_percent}%</span>
                    </div>
                    <div className="w-full h-1.5 rounded-full bg-[var(--surface-elevated)] overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full"
                        style={{ width: `${goal.progress_percent}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* 8. AI ACTION CENTER */}
          <Card>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-indigo-400" />
                <h2 className="text-sm font-semibold text-[var(--fg)]">AI Action Center</h2>
              </div>
              {pendingActionCount > 0 && <Badge tone="warning">{pendingActionCount} pending</Badge>}
            </div>

            {pendingActionCount === 0 ? (
              <div className="text-xs text-[var(--fg-muted)] py-2">
                No pending AI proposals or interventions required.
              </div>
            ) : (
              <div className="space-y-2.5">
                {actionCenter.pending_transaction_plans.map((plan) => (
                  <div
                    key={plan.id}
                    className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] space-y-2 text-xs"
                  >
                    <div className="font-medium text-[var(--fg)]">{plan.intent_summary}</div>
                    <div className="text-[11px] text-[var(--fg-muted)]">
                      {plan.steps_count} staged step{plan.steps_count === 1 ? '' : 's'}
                    </div>
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        loading={busyId === plan.id}
                        onClick={() => handlePlanDecision(plan.id, 'approve')}
                      >
                        Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={busyId === plan.id}
                        onClick={() => handlePlanDecision(plan.id, 'reject')}
                      >
                        Reject
                      </Button>
                    </div>
                  </div>
                ))}

                {actionCenter.pending_approvals.map((app) => (
                  <div
                    key={app.id}
                    className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] space-y-2 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[var(--fg)]">{app.agent_name}</span>
                      <Badge>{app.tool_name}</Badge>
                    </div>
                    <p className="text-[var(--fg-muted)]">{app.action_summary}</p>
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        loading={busyId === app.id}
                        onClick={() => handleApprovalDecision(app.id, 'approved')}
                      >
                        Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={busyId === app.id}
                        onClick={() => handleApprovalDecision(app.id, 'rejected')}
                      >
                        Reject
                      </Button>
                    </div>
                  </div>
                ))}

                {actionCenter.failed_workflows.map((wf) => (
                  <div
                    key={wf.id}
                    className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs flex items-start gap-2"
                  >
                    <XCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                    <div className="min-w-0">
                      <div className="font-medium text-rose-400 truncate">{wf.name}</div>
                      <div className="text-[11px] text-[var(--fg-muted)] truncate">{wf.error_message}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
};
