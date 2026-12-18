import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Coffee,
  Flame,
  Pause,
  Play,
  Plus,
  Square,
  Timer,
} from 'lucide-react';
import { api } from '../../lib/api';
import type { Task } from '../../types';
import { Badge, Button, Card, EmptyState } from '../ui/Primitives';

interface FocusSessionRecord {
  id: string;
  task_id?: string | null;
  project_id?: string | null;
  goal_id?: string | null;
  planned_minutes: number;
  break_minutes: number;
  elapsed_seconds: number;
  status: 'running' | 'paused' | 'completed' | 'abandoned';
  started_at: string;
  ended_at?: string | null;
  distractions: Array<{ at: string; note: string }>;
  notes?: string | null;
}

interface FocusViewProps {
  tasks: Task[];
  onRefreshAll: () => Promise<void>;
}

const formatClock = (seconds: number) => {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
};

export const FocusView: React.FC<FocusViewProps> = ({ tasks, onRefreshAll }) => {
  const [sessions, setSessions] = useState<FocusSessionRecord[]>([]);
  const [activeSession, setActiveSession] = useState<FocusSessionRecord | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [selectedTaskId, setSelectedTaskId] = useState<string>('');
  const [plannedMinutes, setPlannedMinutes] = useState(25);
  const [breakMinutes, setBreakMinutes] = useState(5);
  const [notes, setNotes] = useState('');
  const [distractionInput, setDistractionInput] = useState('');
  const [markTaskDone, setMarkTaskDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSessions = async () => {
    try {
      const res = await api.get<FocusSessionRecord[]>('/focus/sessions');
      setSessions(res.data);
      const ongoing = res.data.find((s) => s.status === 'running' || s.status === 'paused') || null;
      setActiveSession(ongoing);
      if (ongoing) {
        let computed = ongoing.elapsed_seconds || 0;
        if (ongoing.status === 'running') {
          const wallDiff = Math.max(
            0,
            Math.floor((Date.now() - new Date(ongoing.started_at).getTime()) / 1000)
          );
          computed = Math.max(computed, wallDiff);
        }
        setElapsedSeconds(computed);
        setNotes(ongoing.notes || '');
      }
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Could not load focus sessions.');
    }
  };

  useEffect(() => {
    loadSessions();
  }, []);

  useEffect(() => {
    if (!activeSession || activeSession.status !== 'running') return;
    const id = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [activeSession]);

  const handleStart = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.post<FocusSessionRecord>('/focus/sessions', {
        task_id: selectedTaskId || null,
        planned_minutes: plannedMinutes,
        break_minutes: breakMinutes,
        notes: notes || null,
      });
      setActiveSession(res.data);
      setElapsedSeconds(0);
      await loadSessions();
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Could not start session');
    } finally {
      setBusy(false);
    }
  };

  const handlePauseResume = async () => {
    if (!activeSession) return;
    setBusy(true);
    try {
      const action = activeSession.status === 'running' ? 'pause' : 'resume';
      const res = await api.patch<FocusSessionRecord>(`/focus/sessions/${activeSession.id}`, {
        action,
        elapsed_seconds: elapsedSeconds,
        notes,
      });
      setActiveSession(res.data);
    } finally {
      setBusy(false);
    }
  };

  const handleLogDistraction = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeSession || !distractionInput.trim()) return;
    const res = await api.patch<FocusSessionRecord>(`/focus/sessions/${activeSession.id}`, {
      action: 'distraction',
      elapsed_seconds: elapsedSeconds,
      distraction_note: distractionInput.trim(),
    });
    setActiveSession(res.data);
    setDistractionInput('');
  };

  const handleComplete = async () => {
    if (!activeSession) return;
    setBusy(true);
    try {
      await api.post(`/focus/sessions/${activeSession.id}/complete`, {
        elapsed_seconds: Math.max(60, elapsedSeconds),
        mark_task_completed: markTaskDone,
        notes: notes || null,
      });
      setActiveSession(null);
      setElapsedSeconds(0);
      setMarkTaskDone(false);
      await loadSessions();
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  };

  const pendingTasks = tasks.filter((t) => t.status !== 'completed' && t.status !== 'cancelled');
  const activeTaskTitle =
    tasks.find((t) => t.id === activeSession?.task_id)?.title || 'Open Focus Session';

  return (
    <div className="space-y-6 pb-12">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-[var(--fg)] flex items-center gap-2">
            <Timer className="w-6 h-6 text-indigo-400" />
            <span>Deep Focus Mode</span>
          </h1>
          <p className="text-xs text-[var(--fg-muted)] mt-1">
            Persistent task-linked focus timer. Sessions survive page refreshes and automatically log actual duration &amp; calendar blocks on completion.
          </p>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-400">
          {error}
        </div>
      )}

      {!activeSession ? (
        <Card className="space-y-4">
          <h2 className="text-sm font-semibold text-[var(--fg)]">Start a Focus Session</h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <label className="space-y-1 md:col-span-1">
              <span className="text-[var(--fg-muted)] font-medium">Link to Task (Optional)</span>
              <select
                value={selectedTaskId}
                onChange={(e) => setSelectedTaskId(e.target.value)}
                className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                <option value="">General Deep Work</option>
                {pendingTasks.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.title} ({t.estimated_minutes}m est)
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[var(--fg-muted)] font-medium">Focus Duration (min)</span>
              <select
                value={plannedMinutes}
                onChange={(e) => setPlannedMinutes(Number(e.target.value))}
                className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                {[15, 25, 45, 60, 90].map((m) => (
                  <option key={m} value={m}>
                    {m} minutes
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[var(--fg-muted)] font-medium">Break After (min)</span>
              <select
                value={breakMinutes}
                onChange={(e) => setBreakMinutes(Number(e.target.value))}
                className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-[var(--fg)]"
              >
                {[0, 5, 10, 15].map((m) => (
                  <option key={m} value={m}>
                    {m} minutes
                  </option>
                ))}
              </select>
            </label>
          </div>

          <Button onClick={handleStart} loading={busy}>
            <Play className="w-4 h-4 mr-1.5" /> Start Focus Session
          </Button>
        </Card>
      ) : (
        <Card className="space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <Badge tone={activeSession.status === 'running' ? 'primary' : 'warning'}>
                {activeSession.status === 'running' ? 'Active Session' : 'Paused'}
              </Badge>
              <h2 className="text-lg font-bold text-[var(--fg)] mt-1">{activeTaskTitle}</h2>
              <p className="text-xs text-[var(--fg-muted)] flex items-center gap-2 mt-0.5">
                <Flame className="w-3.5 h-3.5 text-amber-400" />
                Target: {activeSession.planned_minutes}m
                <span className="inline-flex items-center gap-1 ml-2">
                  <Coffee className="w-3.5 h-3.5" /> Break: {activeSession.break_minutes}m
                </span>
              </p>
            </div>

            <div className="text-4xl font-mono font-bold text-[var(--fg)]">
              {formatClock(elapsedSeconds)}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" onClick={handlePauseResume} loading={busy}>
              {activeSession.status === 'running' ? (
                <>
                  <Pause className="w-4 h-4 mr-1.5" /> Pause
                </>
              ) : (
                <>
                  <Play className="w-4 h-4 mr-1.5" /> Resume
                </>
              )}
            </Button>

            <Button variant="primary" onClick={handleComplete} loading={busy}>
              <CheckCircle2 className="w-4 h-4 mr-1.5" /> Complete &amp; Log Time
            </Button>

            <Button
              variant="ghost"
              onClick={async () => {
                await api.patch(`/focus/sessions/${activeSession.id}`, {
                  action: 'abandon',
                  elapsed_seconds: elapsedSeconds,
                });
                setActiveSession(null);
                await loadSessions();
              }}
            >
              <Square className="w-3.5 h-3.5 mr-1.5" /> Abandon
            </Button>

            {activeSession.task_id && (
              <label className="flex items-center gap-2 text-xs text-[var(--fg-muted)] cursor-pointer ml-auto">
                <input
                  type="checkbox"
                  checked={markTaskDone}
                  onChange={(e) => setMarkTaskDone(e.target.checked)}
                />
                <span>Also mark linked task completed</span>
              </label>
            )}
          </div>

          {/* Distraction Capture + Notes */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-[var(--border)]">
            <form onSubmit={handleLogDistraction} className="space-y-2 text-xs">
              <span className="font-medium text-[var(--fg)] block">Log Distraction / Thought</span>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={distractionInput}
                  onChange={(e) => setDistractionInput(e.target.value)}
                  placeholder="Quickly park a distraction without losing focus..."
                  className="flex-1 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-1.5 text-[var(--fg)]"
                />
                <Button type="submit" size="sm" variant="secondary">
                  <Plus className="w-3.5 h-3.5" />
                </Button>
              </div>
              {activeSession.distractions?.length > 0 && (
                <ul className="space-y-1 text-[11px] text-[var(--fg-muted)]">
                  {activeSession.distractions.map((d, idx) => (
                    <li key={idx}>• {d.note}</li>
                  ))}
                </ul>
              )}
            </form>

            <label className="space-y-2 text-xs block">
              <span className="font-medium text-[var(--fg)] block">Session Notes</span>
              <textarea
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Key progress, blockers, or next step..."
                className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] p-2.5 text-[var(--fg)]"
              />
            </label>
          </div>
        </Card>
      )}

      {/* Session History */}
      <Card>
        <h3 className="text-sm font-semibold text-[var(--fg)] mb-3">Recent Focus Sessions</h3>
        {sessions.filter((s) => s.status === 'completed' || s.status === 'abandoned').length === 0 ? (
          <EmptyState
            title="No completed focus sessions yet"
            description="Complete a focus session above to log actual minutes on your tasks and timeline."
          />
        ) : (
          <div className="space-y-2">
            {sessions
              .filter((s) => s.status === 'completed' || s.status === 'abandoned')
              .slice(0, 8)
              .map((s) => {
                const taskLabel = tasks.find((t) => t.id === s.task_id)?.title || 'General Focus';
                return (
                  <div
                    key={s.id}
                    className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] flex items-center justify-between text-xs"
                  >
                    <div>
                      <span className="font-medium text-[var(--fg)]">{taskLabel}</span>
                      <div className="text-[11px] text-[var(--fg-muted)]">
                        {new Date(s.started_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[var(--fg)]">
                        {Math.max(1, Math.round(s.elapsed_seconds / 60))}m
                      </span>
                      <Badge tone={s.status === 'completed' ? 'success' : 'neutral'}>{s.status}</Badge>
                    </div>
                  </div>
                );
              })}
          </div>
        )}
      </Card>
    </div>
  );
};
