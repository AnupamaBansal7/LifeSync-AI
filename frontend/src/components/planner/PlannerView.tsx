import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Calendar as CalendarIcon,
  CheckCircle2,
  Clock,
  Download,
  Lock,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { api } from '../../lib/api';
import type { CalendarEvent, DailyPlan } from '../../types';
import { CalendarView } from '../calendar/CalendarView';
import { Badge, Button, Card, EmptyState } from '../ui/Primitives';

interface PlannerViewProps {
  events: CalendarEvent[];
  dailyPlans: DailyPlan[];
  activeRole: string;
  onCreateEvent: (event: any) => Promise<void>;
  onDeleteEvent: (id: string) => Promise<void>;
  onRefreshAll: () => Promise<void>;
}

export const PlannerView: React.FC<PlannerViewProps> = ({
  events,
  dailyPlans,
  activeRole,
  onCreateEvent,
  onDeleteEvent,
  onRefreshAll,
}) => {
  const [tab, setTab] = useState<'planner' | 'calendar'>('planner');
  const [horizonDays, setHorizonDays] = useState<1 | 2 | 7>(1);
  const [breakMinutes, setBreakMinutes] = useState<number>(10);
  const [focusPeriod, setFocusPeriod] = useState<'any' | 'morning' | 'afternoon'>('any');
  const [planResult, setPlanResult] = useState<any>(null);
  const [replanInfo, setReplanInfo] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [applyMsg, setApplyMsg] = useState<string | null>(null);

  const loadPreview = async (horizon = horizonDays) => {
    setBusy(true);
    try {
      const res = await api.get('/planner/plan', { params: { horizon_days: horizon } });
      setPlanResult(res.data);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    loadPreview(horizonDays);
  }, [horizonDays]);

  const handleGeneratePersistent = async () => {
    setBusy(true);
    setApplyMsg(null);
    setReplanInfo(null);
    try {
      const res = await api.post('/planner/generate', {
        horizon_days: horizonDays,
        break_minutes: breakMinutes,
        preferred_focus_period: focusPeriod,
      });
      setPlanResult(res.data);
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleApplyPlan = async () => {
    if (!planResult?.plan_id) return;
    setBusy(true);
    try {
      const res = await api.post(`/planner/${planResult.plan_id}/apply`);
      setApplyMsg(`Applied ${res.data.created_events} block(s) to Calendar.`);
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleReplan = async () => {
    setBusy(true);
    setApplyMsg(null);
    try {
      const res = await api.post('/planner/replan', {});
      setReplanInfo(res.data);
      if (res.data.fresh_plan) setPlanResult(res.data.fresh_plan);
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  };

  const cap = planResult?.capacity_summary;

  return (
    <div className="space-y-6 pb-12">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-[var(--fg)] flex items-center gap-2">
            <CalendarIcon className="w-6 h-6 text-indigo-400" />
            <span>Adaptive Planner &amp; Calendar</span>
          </h1>
          <p className="text-xs text-[var(--fg-muted)] mt-1">
            Constraint-aware deterministic scheduling preserving locked meetings, dependencies, break buffers, and working hours.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <a
            href="/api/v1/calendar/export.ics"
            target="_blank"
            rel="noreferrer"
            className="px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--surface)] text-xs text-[var(--fg)] flex items-center gap-1.5 hover:bg-[var(--surface-elevated)]"
          >
            <Download className="w-3.5 h-3.5" /> Export .ics
          </a>
          <div className="flex rounded-xl bg-[var(--surface)] border border-[var(--border)] p-1 text-xs">
            <button
              type="button"
              onClick={() => setTab('planner')}
              className={`px-3 py-1 rounded-lg cursor-pointer ${
                tab === 'planner' ? 'bg-indigo-600 text-white font-medium' : 'text-[var(--fg-muted)]'
              }`}
            >
              Adaptive Planner
            </button>
            <button
              type="button"
              onClick={() => setTab('calendar')}
              className={`px-3 py-1 rounded-lg cursor-pointer ${
                tab === 'calendar' ? 'bg-indigo-600 text-white font-medium' : 'text-[var(--fg-muted)]'
              }`}
            >
              Calendar Grid
            </button>
          </div>
        </div>
      </div>

      {tab === 'calendar' ? (
        <CalendarView
          events={events}
          dailyPlans={dailyPlans}
          activeRole={activeRole}
          onCreateEvent={onCreateEvent}
          onDeleteEvent={onDeleteEvent}
          onGeneratePlan={handleGeneratePersistent}
        />
      ) : (
        <div className="space-y-6">
          {/* Controls */}
          <Card className="flex flex-wrap items-end gap-4 text-xs">
            <label className="space-y-1">
              <span className="text-[var(--fg-muted)] font-medium block">Horizon</span>
              <select
                value={horizonDays}
                onChange={(e) => setHorizonDays(Number(e.target.value) as 1 | 2 | 7)}
                className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                <option value={1}>Today</option>
                <option value={2}>Today + Tomorrow</option>
                <option value={7}>Weekly Plan (7 Days)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[var(--fg-muted)] font-medium block">Break Buffer (min)</span>
              <select
                value={breakMinutes}
                onChange={(e) => setBreakMinutes(Number(e.target.value))}
                className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                {[0, 5, 10, 15, 30].map((m) => (
                  <option key={m} value={m}>{m}m buffer</option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[var(--fg-muted)] font-medium block">Preferred Focus Period</span>
              <select
                value={focusPeriod}
                onChange={(e) => setFocusPeriod(e.target.value as any)}
                className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                <option value="any">Earliest Available</option>
                <option value="morning">Morning First</option>
                <option value="afternoon">Afternoon First</option>
              </select>
            </label>

            <div className="flex flex-wrap gap-2 ml-auto">
              <Button size="sm" variant="primary" loading={busy} onClick={handleGeneratePersistent}>
                <Sparkles className="w-3.5 h-3.5 mr-1.5" /> Generate Plan
              </Button>
              <Button size="sm" variant="secondary" loading={busy} onClick={handleReplan}>
                <RefreshCw className="w-3.5 h-3.5 mr-1.5" /> Replan Conflicts
              </Button>
              {planResult?.plan_id && (
                <Button size="sm" variant="secondary" loading={busy} onClick={handleApplyPlan}>
                  <CheckCircle2 className="w-3.5 h-3.5 mr-1.5" /> Apply to Calendar
                </Button>
              )}
            </div>
          </Card>

          {applyMsg && (
            <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-400">
              {applyMsg}
            </div>
          )}

          {planResult && (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-2 space-y-4">
                <Card className="space-y-3">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-[var(--fg)]">Proposed Schedule Blocks</h2>
                    <Badge tone="primary">{planResult.scheduled_blocks?.length || 0} blocks</Badge>
                  </div>
                  <p className="text-xs text-[var(--fg-muted)]">{planResult.summary}</p>

                  {(planResult.scheduled_blocks || []).length === 0 ? (
                    <EmptyState
                      title="No blocks placed"
                      description="No pending unblocked tasks fit inside free workday intervals."
                    />
                  ) : (
                    <div className="space-y-2">
                      {planResult.scheduled_blocks.map((b: any, i: number) => (
                        <div
                          key={i}
                          className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] flex items-center justify-between text-xs gap-3"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <Clock className="w-4 h-4 text-indigo-400 shrink-0" />
                            <div className="min-w-0">
                              <div className="font-medium text-[var(--fg)] truncate">{b.title}</div>
                              <div className="text-[11px] font-mono text-[var(--fg-muted)]">
                                {b.date} · {b.time} ({b.estimated_minutes}m)
                              </div>
                            </div>
                          </div>
                          <Badge tone={b.priority === 'urgent' ? 'danger' : 'neutral'}>{b.priority}</Badge>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>

                {/* Fixed commitments */}
                {(planResult.fixed_events || []).length > 0 && (
                  <Card className="space-y-2">
                    <h3 className="text-sm font-semibold text-[var(--fg)] flex items-center gap-1.5">
                      <Lock className="w-4 h-4 text-[var(--fg-muted)]" /> Preserved Commitments
                    </h3>
                    {planResult.fixed_events.map((ev: any) => (
                      <div key={ev.id} className="p-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs flex justify-between">
                        <span className="text-[var(--fg)] font-medium">{ev.title}</span>
                        <span className="font-mono text-[var(--fg-muted)]">
                          {new Date(ev.start_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} –{' '}
                          {new Date(ev.end_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </span>
                      </div>
                    ))}
                  </Card>
                )}
              </div>

              {/* Right Col: Capacity, Conflicts, Infeasible Deadlines & Unscheduled */}
              <div className="space-y-4">
                {cap && (
                  <Card className="space-y-2 text-xs">
                    <h3 className="text-sm font-semibold text-[var(--fg)]">Horizon Capacity</h3>
                    <div className="flex justify-between">
                      <span className="text-[var(--fg-muted)]">Workday budget</span>
                      <span className="font-mono">{cap.available_workday_minutes}m</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-[var(--fg-muted)]">Fixed events</span>
                      <span className="font-mono">{cap.fixed_commitments_minutes}m</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-[var(--fg-muted)]">Planned tasks</span>
                      <span className="font-mono">{cap.scheduled_task_minutes}m</span>
                    </div>
                    <div className="flex justify-between pt-2 border-t border-[var(--border)] font-semibold">
                      <span className="text-emerald-400">Free remaining</span>
                      <span className="font-mono text-emerald-400">{cap.remaining_free_minutes}m</span>
                    </div>
                  </Card>
                )}

                {replanInfo?.detected_collisions?.length > 0 && (
                  <Card className="space-y-2 border-amber-500/40">
                    <h3 className="text-xs font-semibold text-amber-400">Adaptive Replan Collisions Resolved</h3>
                    {replanInfo.detected_collisions.map((c: any, idx: number) => (
                      <div key={idx} className="text-xs text-[var(--fg)]">
                        • {c.title}: {c.reason}
                      </div>
                    ))}
                  </Card>
                )}

                {(planResult.infeasible_deadlines || []).length > 0 && (
                  <Card className="space-y-2 border-rose-500/40">
                    <h3 className="text-xs font-semibold text-rose-400 flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4" /> Infeasible Deadlines
                    </h3>
                    {planResult.infeasible_deadlines.map((item: any) => (
                      <div key={item.task_id} className="text-xs space-y-0.5">
                        <div className="font-medium text-[var(--fg)]">{item.title}</div>
                        <div className="text-[11px] text-rose-400">{item.reason}</div>
                      </div>
                    ))}
                  </Card>
                )}

                {(planResult.unscheduled_tasks || []).length > 0 && (
                  <Card className="space-y-2">
                    <h3 className="text-xs font-semibold text-[var(--fg)]">
                      Unscheduled ({planResult.unscheduled_tasks.length})
                    </h3>
                    {planResult.unscheduled_tasks.map((u: any) => (
                      <div key={u.task_id} className="p-2 rounded-lg bg-[var(--surface-elevated)] text-xs">
                        <div className="font-medium text-[var(--fg)]">{u.title}</div>
                        <div className="text-[11px] text-[var(--fg-muted)]">{u.reason}</div>
                      </div>
                    ))}
                  </Card>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
