import React, { useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ArrowRightCircle,
  CheckCircle2,
  Inbox,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
} from 'lucide-react';
import type { InboxEntityType, InboxItem } from '../../types';
import { Badge, Button, Card, EmptyState, ErrorState, SkeletonBlock } from '../ui/Primitives';

interface InboxViewProps {
  items: InboxItem[];
  isLoading: boolean;
  isError: boolean;
  activeRole: string;
  onRetryLoad: () => void;
  onCapture: (payload: { raw_content: string; source?: string; auto_classify?: boolean }) => Promise<any>;
  onClassify: (id: string) => Promise<any>;
  onUpdateItem: (id: string, payload: any) => Promise<any>;
  onConvert: (id: string, payload: any) => Promise<any>;
  onDelete: (id: string) => Promise<any>;
  onNavigateTab: (tab: string) => void;
}

const ENTITY_OPTIONS: Array<{ value: InboxEntityType; label: string }> = [
  { value: 'task', label: 'Task' },
  { value: 'goal', label: 'Goal' },
  { value: 'project', label: 'Project' },
  { value: 'habit', label: 'Habit' },
  { value: 'calendar_event', label: 'Calendar Event' },
  { value: 'knowledge', label: 'Knowledge Item' },
  { value: 'reminder', label: 'Reminder' },
  { value: 'note', label: 'Note' },
];

const ENTITY_ROUTE_MAP: Record<InboxEntityType, string> = {
  task: '/tasks',
  reminder: '/tasks',
  goal: '/goals',
  project: '/projects',
  habit: '/habits',
  calendar_event: '/planner',
  knowledge: '/knowledge',
  note: '/knowledge',
};

const STATUS_BADGE: Record<string, 'neutral' | 'primary' | 'success' | 'warning' | 'danger'> = {
  unprocessed: 'neutral',
  processing: 'primary',
  needs_clarification: 'warning',
  ready_for_review: 'primary',
  converted: 'success',
  archived: 'neutral',
  failed: 'danger',
};

export const InboxView: React.FC<InboxViewProps> = ({
  items,
  isLoading,
  isError,
  activeRole,
  onRetryLoad,
  onCapture,
  onClassify,
  onUpdateItem,
  onConvert,
  onDelete,
  onNavigateTab,
}) => {
  const [rawInput, setRawInput] = useState('');
  const [capturing, setCapturing] = useState(false);
  const [captureError, setCaptureError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('active');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [draftEdits, setDraftEdits] = useState<Record<string, Record<string, any>>>({});

  const getDraft = (item: InboxItem) => ({
    entity_type:
      draftEdits[item.id]?.entity_type ??
      item.proposed_entity_type ??
      item.extracted_payload?.proposed_entity_type ??
      'task',
    title: draftEdits[item.id]?.title ?? item.extracted_payload?.title ?? item.raw_content.slice(0, 100),
    priority: draftEdits[item.id]?.priority ?? item.extracted_payload?.priority ?? 'medium',
    estimated_minutes:
      draftEdits[item.id]?.estimated_minutes ?? item.extracted_payload?.estimated_minutes ?? 30,
    deadline_iso: draftEdits[item.id]?.deadline_iso ?? item.extracted_payload?.deadline_iso ?? '',
    role_context:
      draftEdits[item.id]?.role_context ??
      item.extracted_payload?.role_context ??
      (activeRole === 'all' ? 'personal' : activeRole),
  });

  const patchDraft = (id: string, patch: Record<string, any>) => {
    setDraftEdits((prev) => ({ ...prev, [id]: { ...(prev[id] || {}), ...patch } }));
  };

  const handleCaptureSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const content = rawInput.trim();
    if (!content) return;
    setCapturing(true);
    setCaptureError(null);
    try {
      await onCapture({ raw_content: content, source: 'web', auto_classify: true });
      setRawInput('');
    } catch (err: any) {
      setCaptureError(err?.response?.data?.detail || 'Could not capture item.');
    } finally {
      setCapturing(false);
    }
  };

  const filteredItems = items.filter((item) => {
    if (statusFilter === 'active') {
      return !['converted', 'archived'].includes(item.status);
    }
    if (statusFilter === 'all') return true;
    return item.status === statusFilter;
  });

  return (
    <div className="space-y-6 pb-12">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-[var(--fg)] flex items-center gap-2">
            <Inbox className="w-6 h-6 text-indigo-400" />
            <span>Universal Life Inbox</span>
          </h1>
          <p className="text-xs text-[var(--fg-muted)] mt-1">
            Capture thoughts, deadlines, links, or commitments in natural language. Edit extracted details and convert idempotently into any LifeSync entity.
          </p>
        </div>
        <Badge tone="neutral">Shortcut: Ctrl+Shift+M</Badge>
      </div>

      {/* Capture Composer */}
      <Card>
        <form onSubmit={handleCaptureSubmit} className="space-y-3">
          <label htmlFor="universal-capture-input" className="block text-xs font-semibold text-[var(--fg)]">
            Quick Capture
          </label>
          <textarea
            id="universal-capture-input"
            value={rawInput}
            onChange={(e) => setRawInput(e.target.value)}
            rows={2}
            placeholder="e.g. I need to submit the project report before next Monday and spend two hours reviewing it"
            className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3.5 py-2.5 text-sm text-[var(--fg)] placeholder:text-[var(--fg-muted)] focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
          />
          {captureError && <p className="text-xs text-rose-400">{captureError}</p>}
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-[var(--fg-muted)]">
              Original captured text is always preserved separately from extracted structure.
            </span>
            <Button type="submit" loading={capturing} size="sm">
              <Plus className="w-3.5 h-3.5 mr-1.5" /> Capture &amp; Classify
            </Button>
          </div>
        </form>
      </Card>

      {/* Filter Tabs */}
      <div className="flex flex-wrap gap-2">
        {[
          { key: 'active', label: 'Triage Queue' },
          { key: 'needs_clarification', label: 'Needs Clarification' },
          { key: 'ready_for_review', label: 'Ready to Convert' },
          { key: 'converted', label: 'Converted' },
          { key: 'failed', label: 'Failed' },
          { key: 'archived', label: 'Archived' },
          { key: 'all', label: 'All' },
        ].map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setStatusFilter(tab.key)}
            className={`px-3 py-1.5 rounded-xl text-xs font-medium transition cursor-pointer ${
              statusFilter === tab.key
                ? 'bg-indigo-600 text-white'
                : 'bg-[var(--surface)] border border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Items List */}
      {isLoading ? (
        <div className="space-y-3">
          <SkeletonBlock className="h-28 w-full" />
          <SkeletonBlock className="h-28 w-full" />
        </div>
      ) : isError ? (
        <ErrorState message="Failed to load Universal Life Inbox." onRetry={onRetryLoad} />
      ) : filteredItems.length === 0 ? (
        <EmptyState
          title="Inbox queue is clear"
          description="Use the box above or press Ctrl+Shift+M from any page to capture tasks, ideas, events, or goals."
        />
      ) : (
        <div className="space-y-4">
          {filteredItems.map((item) => {
            const draft = getDraft(item);
            const ambiguities = item.extracted_payload?.ambiguities || [];
            const confidence = item.extracted_payload?.confidence;
            const isConverted = item.status === 'converted';

            return (
              <Card key={item.id} className="space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={STATUS_BADGE[item.status] || 'neutral'}>
                        {item.status.replace(/_/g, ' ')}
                      </Badge>
                      <Badge tone="neutral">{item.source}</Badge>
                      {typeof confidence === 'number' && (
                        <span className="text-[11px] font-mono text-[var(--fg-muted)]">
                          Confidence: {Math.round(confidence * 100)}% ({item.extracted_payload?.classified_by || 'auto'})
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-[var(--fg)] font-medium break-words">
                      &ldquo;{item.raw_content}&rdquo;
                    </p>
                    {item.last_error && (
                      <p className="text-xs text-rose-400">Classification error: {item.last_error}</p>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {!isConverted && (
                      <button
                        type="button"
                        onClick={async () => {
                          setBusyId(item.id);
                          try {
                            await onClassify(item.id);
                          } finally {
                            setBusyId(null);
                          }
                        }}
                        title="Re-run classification"
                        className="p-2 rounded-lg text-[var(--fg-muted)] hover:text-indigo-400 hover:bg-[var(--surface-elevated)] cursor-pointer"
                      >
                        <RefreshCw className={`w-4 h-4 ${busyId === item.id ? 'animate-spin' : ''}`} />
                      </button>
                    )}
                    {item.status !== 'archived' && !isConverted && (
                      <button
                        type="button"
                        onClick={() => onUpdateItem(item.id, { status: 'archived' })}
                        title="Archive"
                        className="p-2 rounded-lg text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] cursor-pointer"
                      >
                        <Archive className="w-4 h-4" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onDelete(item.id)}
                      title="Delete inbox item"
                      className="p-2 rounded-lg text-[var(--fg-muted)] hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {ambiguities.length > 0 && !isConverted && (
                  <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-400 flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                    <div>
                      <span className="font-semibold">Clarification needed: </span>
                      {ambiguities.join(' ')}
                    </div>
                  </div>
                )}

                {isConverted ? (
                  <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs">
                    <div className="flex items-center gap-2 text-emerald-400 font-medium">
                      <CheckCircle2 className="w-4 h-4" />
                      <span>
                        Converted into <strong className="capitalize">{item.converted_entity_type}</strong>
                      </span>
                    </div>
                    {item.converted_entity_type && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() =>
                          onNavigateTab(ENTITY_ROUTE_MAP[item.converted_entity_type as InboxEntityType] || '/tasks')
                        }
                      >
                        View {item.converted_entity_type.replace('_', ' ')} <ArrowRightCircle className="w-3.5 h-3.5 ml-1" />
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="p-3.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] space-y-3">
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                      <label className="space-y-1">
                        <span className="text-[var(--fg-muted)] font-medium">Convert as</span>
                        <select
                          value={draft.entity_type}
                          onChange={(e) => patchDraft(item.id, { entity_type: e.target.value })}
                          className="w-full rounded-lg bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5 text-[var(--fg)]"
                        >
                          {ENTITY_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </label>

                      <label className="space-y-1 md:col-span-2">
                        <span className="text-[var(--fg-muted)] font-medium">Extracted Title</span>
                        <input
                          type="text"
                          value={draft.title}
                          onChange={(e) => patchDraft(item.id, { title: e.target.value })}
                          className="w-full rounded-lg bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5 text-[var(--fg)]"
                        />
                      </label>

                      <label className="space-y-1">
                        <span className="text-[var(--fg-muted)] font-medium">Priority</span>
                        <select
                          value={draft.priority}
                          onChange={(e) => patchDraft(item.id, { priority: e.target.value })}
                          className="w-full rounded-lg bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5 text-[var(--fg)]"
                        >
                          <option value="low">Low</option>
                          <option value="medium">Medium</option>
                          <option value="high">High</option>
                          <option value="urgent">Urgent</option>
                        </select>
                      </label>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs items-end">
                      <label className="space-y-1">
                        <span className="text-[var(--fg-muted)] font-medium">Duration (min)</span>
                        <input
                          type="number"
                          min={5}
                          max={1440}
                          value={draft.estimated_minutes}
                          onChange={(e) =>
                            patchDraft(item.id, { estimated_minutes: Number(e.target.value) || 30 })
                          }
                          className="w-full rounded-lg bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5 text-[var(--fg)]"
                        />
                      </label>

                      <label className="space-y-1">
                        <span className="text-[var(--fg-muted)] font-medium">Deadline (ISO / Optional)</span>
                        <input
                          type="text"
                          value={draft.deadline_iso}
                          placeholder="YYYY-MM-DDTHH:MM:SSZ"
                          onChange={(e) => patchDraft(item.id, { deadline_iso: e.target.value })}
                          className="w-full rounded-lg bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5 text-[var(--fg)] font-mono text-[11px]"
                        />
                      </label>

                      <div className="flex justify-end gap-2">
                        <Button
                          size="sm"
                          variant="secondary"
                          loading={busyId === item.id}
                          onClick={async () => {
                            setBusyId(item.id);
                            try {
                              await onUpdateItem(item.id, {
                                proposed_entity_type: draft.entity_type,
                                extracted_payload: {
                                  ...item.extracted_payload,
                                  title: draft.title,
                                  priority: draft.priority,
                                  estimated_minutes: draft.estimated_minutes,
                                  deadline_iso: draft.deadline_iso || null,
                                },
                              });
                            } finally {
                              setBusyId(null);
                            }
                          }}
                        >
                          Save Edits
                        </Button>
                        <Button
                          size="sm"
                          variant="primary"
                          loading={busyId === item.id}
                          onClick={async () => {
                            setBusyId(item.id);
                            try {
                              await onConvert(item.id, {
                                entity_type: draft.entity_type,
                                title: draft.title,
                                priority: draft.priority,
                                estimated_minutes: draft.estimated_minutes,
                                deadline_iso: draft.deadline_iso || null,
                                role_context: draft.role_context,
                              });
                            } finally {
                              setBusyId(null);
                            }
                          }}
                        >
                          <Sparkles className="w-3.5 h-3.5 mr-1.5" /> Convert
                        </Button>
                      </div>
                    </div>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
};
