import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  FileText,
  FolderKanban,
  Target,
  Timer,
} from 'lucide-react';
import { api } from '../../lib/api';
import { Badge, Button, Card, EmptyState, ErrorState, SkeletonBlock } from '../ui/Primitives';

interface ProjectDetailViewProps {
  projectId: string;
  onBack: () => void;
  onNavigateTab: (tab: string) => void;
}

export const ProjectDetailView: React.FC<ProjectDetailViewProps> = ({
  projectId,
  onBack,
  onNavigateTab,
}) => {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [noteInput, setNoteInput] = useState('');
  const [decisionInput, setDecisionInput] = useState('');
  const [rationaleInput, setRationaleInput] = useState('');

  const loadWorkspace = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get(`/projects/${projectId}/workspace`);
      setData(res.data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Could not load project workspace.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadWorkspace();
  }, [projectId]);

  if (loading) {
    return (
      <div className="space-y-4">
        <SkeletonBlock className="h-24 w-full" />
        <SkeletonBlock className="h-64 w-full" />
      </div>
    );
  }

  if (error || !data) {
    return <ErrorState message={error || 'Project not found'} onRetry={loadWorkspace} />;
  }

  const { project, tasks, goals, blockers, documents, focus_minutes_total, activity } = data;

  return (
    <div className="space-y-6 pb-12">
      <div className="flex items-center justify-between gap-3">
        <Button variant="ghost" size="sm" onClick={onBack}>
          <ArrowLeft className="w-4 h-4 mr-1.5" /> Back to Projects
        </Button>
        <Badge tone="primary">{project.progress_percent}% Complete</Badge>
      </div>

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-[var(--fg)] flex items-center gap-2">
              <FolderKanban className="w-6 h-6 text-indigo-400" />
              <span>{project.name}</span>
            </h1>
            {project.description && (
              <p className="text-xs text-[var(--fg-muted)] mt-1">{project.description}</p>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs font-mono text-[var(--fg-muted)]">
            <Timer className="w-4 h-4 text-indigo-400" />
            <span>{focus_minutes_total}m logged focus</span>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          {/* Kanban / Tasks */}
          <Card>
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold text-[var(--fg)]">Project Tasks ({tasks.length})</h2>
              <button
                type="button"
                onClick={() => onNavigateTab('/tasks')}
                className="text-xs text-indigo-400 hover:underline cursor-pointer"
              >
                Open Tasks Board
              </button>
            </div>
            {tasks.length === 0 ? (
              <EmptyState title="No linked tasks" description="Link tasks to this project to track real completion velocity." />
            ) : (
              <div className="space-y-2">
                {tasks.map((t: any) => (
                  <div
                    key={t.id}
                    className="p-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] flex items-center justify-between text-xs"
                  >
                    <div className="flex items-center gap-2">
                      <CheckCircle2
                        className={`w-4 h-4 ${t.status === 'completed' ? 'text-emerald-400' : 'text-[var(--fg-muted)]'}`}
                      />
                      <span className={t.status === 'completed' ? 'line-through text-[var(--fg-muted)]' : 'text-[var(--fg)] font-medium'}>
                        {t.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge>{t.status.replace('_', ' ')}</Badge>
                      <Badge tone={t.priority === 'urgent' ? 'danger' : 'neutral'}>{t.priority}</Badge>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Notes & Decisions */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Card className="space-y-3">
              <h3 className="text-sm font-semibold text-[var(--fg)]">Project Notes</h3>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!noteInput.trim()) return;
                  await api.post(`/projects/${project.id}/notes`, { content: noteInput.trim() });
                  setNoteInput('');
                  await loadWorkspace();
                }}
                className="flex gap-2"
              >
                <input
                  type="text"
                  value={noteInput}
                  onChange={(e) => setNoteInput(e.target.value)}
                  placeholder="Add project note..."
                  className="flex-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] px-2.5 py-1.5 text-xs text-[var(--fg)]"
                />
                <Button type="submit" size="sm">Save</Button>
              </form>
              <div className="space-y-2 text-xs">
                {(project.notes || []).map((n: any, idx: number) => (
                  <div key={n.id || idx} className="p-2 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)]">
                    <div className="font-medium text-[var(--fg)]">{n.content || String(n)}</div>
                  </div>
                ))}
              </div>
            </Card>

            <Card className="space-y-3">
              <h3 className="text-sm font-semibold text-[var(--fg)]">Decision Log</h3>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!decisionInput.trim()) return;
                  await api.post(`/projects/${project.id}/decisions`, {
                    decision: decisionInput.trim(),
                    rationale: rationaleInput.trim() || 'Recorded in project workspace',
                  });
                  setDecisionInput('');
                  setRationaleInput('');
                  await loadWorkspace();
                }}
                className="space-y-2"
              >
                <input
                  type="text"
                  value={decisionInput}
                  onChange={(e) => setDecisionInput(e.target.value)}
                  placeholder="Decision made..."
                  className="w-full rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] px-2.5 py-1.5 text-xs text-[var(--fg)]"
                />
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={rationaleInput}
                    onChange={(e) => setRationaleInput(e.target.value)}
                    placeholder="Rationale..."
                    className="flex-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] px-2.5 py-1.5 text-xs text-[var(--fg)]"
                  />
                  <Button type="submit" size="sm">Log</Button>
                </div>
              </form>
              <div className="space-y-2 text-xs">
                {(project.decisions || []).map((d: any, idx: number) => (
                  <div key={d.id || idx} className="p-2 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)]">
                    <div className="font-semibold text-[var(--fg)]">{d.decision}</div>
                    <div className="text-[11px] text-[var(--fg-muted)]">{d.rationale}</div>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>

        {/* Right Sidebar: Blockers, Goals, Docs, Activity */}
        <div className="space-y-6">
          <Card className="space-y-2">
            <h3 className="text-sm font-semibold text-[var(--fg)] flex items-center gap-1.5">
              <AlertTriangle className="w-4 h-4 text-amber-400" /> Blockers ({blockers.length})
            </h3>
            {blockers.length === 0 ? (
              <p className="text-xs text-[var(--fg-muted)]">No blocked tasks in this project.</p>
            ) : (
              blockers.map((b: any) => (
                <div key={b.id} className="p-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-400">
                  {b.title}
                </div>
              ))
            )}
          </Card>

          <Card className="space-y-2">
            <h3 className="text-sm font-semibold text-[var(--fg)] flex items-center gap-1.5">
              <Target className="w-4 h-4 text-emerald-400" /> Linked Goals ({goals.length})
            </h3>
            {goals.length === 0 ? (
              <p className="text-xs text-[var(--fg-muted)]">No goals linked yet.</p>
            ) : (
              goals.map((g: any) => (
                <div key={g.id} className="p-2 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] text-xs space-y-1">
                  <div className="flex justify-between font-medium text-[var(--fg)]">
                    <span>{g.title}</span>
                    <span>{g.progress_percent}%</span>
                  </div>
                </div>
              ))
            )}
          </Card>

          <Card className="space-y-2">
            <h3 className="text-sm font-semibold text-[var(--fg)] flex items-center gap-1.5">
              <FileText className="w-4 h-4 text-indigo-400" /> Linked Knowledge ({documents.length})
            </h3>
            {documents.length === 0 ? (
              <p className="text-xs text-[var(--fg-muted)]">No documents attached to this project.</p>
            ) : (
              documents.map((doc: any) => (
                <div key={doc.id} className="p-2 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] text-xs">
                  <div className="font-medium text-[var(--fg)]">{doc.title}</div>
                </div>
              ))
            )}
          </Card>

          {activity.length > 0 && (
            <Card className="space-y-2">
              <h3 className="text-sm font-semibold text-[var(--fg)]">Recent Activity</h3>
              {activity.slice(0, 5).map((a: any) => (
                <div key={a.id} className="text-[11px] text-[var(--fg-muted)]">
                  • {a.event_type} ({new Date(a.created_at).toLocaleString()})
                </div>
              ))}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
};
