import React, { useEffect, useState } from 'react';
import {
  Archive,
  Bot,
  Check,
  Compass,
  Edit3,
  MessageSquare,
  Mic,
  MicOff,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import type { ActionApproval, AgentTraceItem, ClarificationCardData, ExecutionStep, TransactionPlan } from '../../types';
import { ShadowDiffCard } from '../executions/ShadowDiffCard';
import { ClarificationCard } from '../chat/ClarificationCard';
import { AgentCollaborationStrip } from '../chat/AgentCollaborationStrip';
import { useVoiceConversation } from '../../hooks/useVoiceConversation';

export interface ConversationSummary {
  id: string;
  title: string;
  active_role: string;
  is_archived?: boolean;
  updated_at?: string;
}

export interface AssistantMessage {
  sender: 'user' | 'assistant';
  content: string;
  intent?: string;
  latency?: number;
  latency_ms?: number;
  steps?: ExecutionStep[];
  approvals?: ActionApproval[];
  plan?: TransactionPlan;
  transaction_plan?: TransactionPlan;
  card?: ClarificationCardData;
  clarification_card?: ClarificationCardData;
  agent_trace?: AgentTraceItem[];
  spoken_reply?: string;
  isError?: boolean;
}

interface AssistantProps {
  chatHistory: AssistantMessage[];
  agentBusy: boolean;
  onSendMessage: (msg: string, role?: string, agentName?: string) => Promise<void>;
  onStopGeneration?: () => void;
  onRetryLast?: () => void;
  pendingApprovals: ActionApproval[];
  onDecideApproval: (id: string, decision: 'approved' | 'rejected') => Promise<void>;
  activeRole: string;
  onSelectRole: (role: string) => void;
  availableRoles: string[];
  conversations?: ConversationSummary[];
  activeConversationId?: string | null;
  onSelectConversation?: (id: string) => void;
  onNewConversation?: () => void;
  onRenameConversation?: (id: string, title: string) => Promise<void>;
  onArchiveConversation?: (id: string) => Promise<void>;
  onDeleteConversation?: (id: string) => Promise<void>;
}

const SafeMarkdown: React.FC<{ content: string }> = ({ content }) => {
  const blocks = content.split(/(```[\s\S]*?```)/g);
  return (
    <div className="space-y-2 text-xs sm:text-sm leading-relaxed break-words">
      {blocks.map((block, bIdx) => {
        if (block.startsWith('```') && block.endsWith('```')) {
          const code = block.slice(3, -3).replace(/^[a-zA-Z0-9_-]+\n/, '');
          return (
            <pre
              key={bIdx}
              className="p-3 rounded-xl bg-black/40 border border-slate-800 overflow-x-auto font-mono text-[11px] text-indigo-200"
            >
              <code>{code}</code>
            </pre>
          );
        }
        return (
          <div key={bIdx} className="space-y-1 whitespace-pre-wrap">
            {block.split('\n').map((line, lIdx) => {
              const trimmed = line.trim();
              if (trimmed.startsWith('### ') || trimmed.startsWith('## ')) {
                return (
                  <div key={lIdx} className="font-semibold text-[var(--fg)] pt-1">
                    {trimmed.replace(/^#{2,3}\s+/, '')}
                  </div>
                );
              }
              if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
                return (
                  <div key={lIdx} className="flex items-start gap-2 pl-1">
                    <span className="text-indigo-400">•</span>
                    <span>{trimmed.slice(2)}</span>
                  </div>
                );
              }
              return <div key={lIdx}>{line || '\u00A0'}</div>;
            })}
          </div>
        );
      })}
    </div>
  );
};

export const AIAssistantWorkspace: React.FC<AssistantProps> = ({
  chatHistory,
  agentBusy,
  onSendMessage,
  onStopGeneration,
  onRetryLast,
  pendingApprovals,
  onDecideApproval,
  activeRole,
  onSelectRole,
  availableRoles,
  conversations = [],
  activeConversationId,
  onSelectConversation,
  onNewConversation,
  onRenameConversation,
  onArchiveConversation,
  onDeleteConversation,
}) => {
  const [input, setInput] = useState('');
  const [convSearch, setConvSearch] = useState('');
  const [editingConvId, setEditingConvId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState('');

  const {
    isListening,
    isSupported: isVoiceSupported,
    voiceReadbackEnabled,
    setVoiceReadbackEnabled,
    toggleListening,
    speak,
  } = useVoiceConversation({
    onTranscript: (text) => {
      setInput(text);
    },
  });

  useEffect(() => {
    if (!voiceReadbackEnabled || chatHistory.length === 0) return;
    const last = chatHistory[chatHistory.length - 1];
    if (last?.sender === 'assistant' && !agentBusy) {
      speak(last.spoken_reply || last.content);
    }
  }, [chatHistory, agentBusy, voiceReadbackEnabled, speak]);

  const suggestedPromptsByRole: Record<string, string[]> = {
    personal: [
      'Plan my day based on my upcoming priorities and habits.',
      'I want to learn FastAPI in 30 days. Plan it around my schedule.',
      'Remember that I prefer morning focus work before noon.',
    ],
    student: [
      'I have an exam next week. Create a structured study plan.',
      'Break down my capstone project into milestones and tasks.',
    ],
    professional: [
      'Protect a 90-minute focus block for deliverables tomorrow morning.',
      'Review my upcoming deadlines and flag overdue risks.',
    ],
  };

  const currentPrompts = suggestedPromptsByRole[activeRole] || suggestedPromptsByRole.personal;
  const filteredConversations = conversations.filter((c) =>
    convSearch.trim() ? c.title.toLowerCase().includes(convSearch.trim().toLowerCase()) : true
  );

  const handleSend = async (textToSend?: string) => {
    const text = (textToSend ?? input).trim();
    if (!text || agentBusy) return;
    setInput('');
    await onSendMessage(text, activeRole);
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-4 gap-5 h-[calc(100vh-140px)]">
      {/* Left Column: Persistent Conversations, Role Context & Prompts */}
      <div className="hidden lg:flex flex-col gap-4 col-span-1 rounded-2xl bg-[var(--surface)] border border-[var(--border)] p-4 overflow-y-auto">
        {/* Conversations Switcher */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[var(--fg)] flex items-center gap-1.5">
              <MessageSquare className="w-3.5 h-3.5 text-indigo-400" />
              Conversations
            </span>
            {onNewConversation && (
              <button
                type="button"
                onClick={onNewConversation}
                title="Start new conversation"
                className="px-2 py-1 rounded-lg bg-indigo-600 text-white text-[11px] font-medium flex items-center gap-1 cursor-pointer"
              >
                <Plus className="w-3 h-3" /> New
              </button>
            )}
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[var(--fg-muted)] absolute left-2.5 top-2" />
            <input
              type="text"
              value={convSearch}
              onChange={(e) => setConvSearch(e.target.value)}
              placeholder="Search chats..."
              className="w-full pl-8 pr-2.5 py-1.5 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg)]"
            />
          </div>

          <div className="space-y-1 max-h-44 overflow-y-auto">
            {filteredConversations.length === 0 ? (
              <p className="text-[11px] text-[var(--fg-muted)] py-2">No saved conversations yet.</p>
            ) : (
              filteredConversations.map((c) => (
                <div
                  key={c.id}
                  className={`group flex items-center justify-between gap-1 px-2.5 py-1.5 rounded-lg text-xs transition ${
                    activeConversationId === c.id
                      ? 'bg-indigo-600/20 text-indigo-300 border border-indigo-500/30'
                      : 'text-[var(--fg-muted)] hover:bg-[var(--surface-elevated)]'
                  }`}
                >
                  {editingConvId === c.id ? (
                    <form
                      onSubmit={async (e) => {
                        e.preventDefault();
                        if (onRenameConversation && editingTitle.trim()) {
                          await onRenameConversation(c.id, editingTitle.trim());
                        }
                        setEditingConvId(null);
                      }}
                      className="flex-1 flex gap-1"
                    >
                      <input
                        autoFocus
                        value={editingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        className="flex-1 bg-[var(--surface)] border border-[var(--border)] rounded px-1.5 py-0.5 text-[11px] text-[var(--fg)]"
                      />
                      <button type="submit" className="text-emerald-400 cursor-pointer">
                        <Check className="w-3 h-3" />
                      </button>
                    </form>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => onSelectConversation?.(c.id)}
                        className="flex-1 text-left truncate cursor-pointer"
                      >
                        {c.title}
                      </button>
                      <div className="hidden group-hover:flex items-center gap-1 shrink-0">
                        {onRenameConversation && (
                          <button
                            type="button"
                            onClick={() => {
                              setEditingConvId(c.id);
                              setEditingTitle(c.title);
                            }}
                            title="Rename"
                            className="p-0.5 hover:text-[var(--fg)] cursor-pointer"
                          >
                            <Edit3 className="w-3 h-3" />
                          </button>
                        )}
                        {onArchiveConversation && (
                          <button
                            type="button"
                            onClick={() => onArchiveConversation(c.id)}
                            title="Archive"
                            className="p-0.5 hover:text-amber-400 cursor-pointer"
                          >
                            <Archive className="w-3 h-3" />
                          </button>
                        )}
                        {onDeleteConversation && (
                          <button
                            type="button"
                            onClick={() => onDeleteConversation(c.id)}
                            title="Delete"
                            className="p-0.5 hover:text-rose-400 cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </div>
              ))
            )}
          </div>
        </div>

        {/* Context Role Switcher */}
        <div className="pt-3 border-t border-[var(--border)]">
          <div className="flex items-center gap-2 text-indigo-400 font-semibold text-xs uppercase tracking-wider mb-2">
            <Compass className="w-3.5 h-3.5" /> Active Context
          </div>
          <select
            value={activeRole}
            onChange={(e) => onSelectRole(e.target.value)}
            className="w-full px-3 py-1.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs font-medium capitalize text-[var(--fg)] outline-none"
          >
            <option value="personal">Personal Life</option>
            {availableRoles.map((r) => (
              <option key={r} value={r} className="capitalize">
                {r}
              </option>
            ))}
          </select>
        </div>

        {/* Suggested Prompts */}
        <div className="pt-3 border-t border-[var(--border)] space-y-2">
          <div className="text-[11px] font-semibold text-[var(--fg-muted)] flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
            <span>Quick Prompts</span>
          </div>
          {currentPrompts.map((prompt, idx) => (
            <button
              key={idx}
              type="button"
              disabled={agentBusy}
              onClick={() => handleSend(prompt)}
              className="w-full text-left p-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] hover:border-indigo-500/40 text-xs text-[var(--fg)] transition cursor-pointer leading-relaxed"
            >
              {prompt}
            </button>
          ))}
        </div>

        {pendingApprovals.length > 0 && (
          <div className="pt-3 border-t border-[var(--border)] space-y-2">
            <div className="flex items-center gap-1.5 text-amber-400 text-xs font-semibold">
              <ShieldCheck className="w-4 h-4" />
              <span>Pending Approvals ({pendingApprovals.length})</span>
            </div>
            {pendingApprovals.map((ap) => (
              <div
                key={ap.id}
                className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs space-y-2"
              >
                <p className="text-[var(--fg)] font-medium leading-tight">{ap.action_summary}</p>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onDecideApproval(ap.id, 'approved')}
                    className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[10px] font-semibold cursor-pointer flex items-center gap-1"
                  >
                    <Check className="w-3 h-3" /> Approve
                  </button>
                  <button
                    type="button"
                    onClick={() => onDecideApproval(ap.id, 'rejected')}
                    className="px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] text-[var(--fg-muted)] text-[10px] cursor-pointer flex items-center gap-1"
                  >
                    <X className="w-3 h-3" /> Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Right Column: Main Persistent Chat Workspace */}
      <div className="col-span-1 lg:col-span-3 rounded-2xl bg-[var(--surface)] border border-[var(--border)] flex flex-col justify-between overflow-hidden">
        {/* Header */}
        <div className="p-4 border-b border-[var(--border)] flex items-center justify-between bg-[var(--surface-elevated)]">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-indigo-500/15 text-indigo-400 border border-indigo-500/30">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <div className="text-xs font-bold text-[var(--fg)] flex items-center gap-2">
                <span>LifeSync Assistant</span>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-400 uppercase">
                  {activeRole}
                </span>
              </div>
              <div className="text-[10px] text-[var(--fg-muted)]">
                Context-aware planning, Shadow Execution approvals, persistent history &amp; RAG citations
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {onRetryLast && chatHistory.length > 0 && !agentBusy && (
              <button
                type="button"
                onClick={onRetryLast}
                className="px-2.5 py-1.5 rounded-xl border border-[var(--border)] text-xs text-[var(--fg-muted)] hover:text-[var(--fg)] flex items-center gap-1 cursor-pointer"
                title="Regenerate last reply"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Retry
              </button>
            )}
            <button
              type="button"
              onClick={() => setVoiceReadbackEnabled(!voiceReadbackEnabled)}
              className={`p-2 rounded-xl border transition cursor-pointer ${
                voiceReadbackEnabled
                  ? 'text-indigo-400 border-indigo-500/40 bg-indigo-500/15'
                  : 'text-[var(--fg-muted)] border-[var(--border)] hover:text-[var(--fg)]'
              }`}
              title={voiceReadbackEnabled ? 'Voice readback enabled' : 'Enable voice readback'}
            >
              {voiceReadbackEnabled ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
            </button>
          </div>
        </div>

        {/* Message Stream */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4">
          {chatHistory.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-center p-6 space-y-3">
              <div className="p-4 rounded-2xl bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                <Bot className="w-8 h-8" />
              </div>
              <h3 className="text-base font-bold text-[var(--fg)]">How can LifeSync assist you today?</h3>
              <p className="text-xs text-[var(--fg-muted)] max-w-md">
                Ask me to build a 30-day learning roadmap, schedule focus blocks around your calendar, or search your ingested knowledge documents.
              </p>
            </div>
          ) : (
            chatHistory.map((msg, idx) => {
              const isUser = msg.sender === 'user';
              const txPlan = msg.plan || msg.transaction_plan;
              const clarCard = msg.card || msg.clarification_card;
              const latency = msg.latency || msg.latency_ms;
              return (
                <div key={idx} className={`flex flex-col ${isUser ? 'items-end' : 'items-start'} space-y-1.5`}>
                  <div
                    className={`max-w-[85%] sm:max-w-[78%] p-4 rounded-2xl ${
                      isUser
                        ? 'bg-indigo-600 text-white rounded-br-sm'
                        : msg.isError
                        ? 'bg-rose-500/10 border border-rose-500/40 text-rose-300 rounded-bl-sm'
                        : 'bg-[var(--surface-elevated)] border border-[var(--border)] text-[var(--fg)] rounded-bl-sm'
                    }`}
                  >
                    {!isUser && msg.agent_trace && msg.agent_trace.length > 0 && (
                      <AgentCollaborationStrip trace={msg.agent_trace} />
                    )}
                    <SafeMarkdown content={msg.content || ''} />

                    {!isUser && (latency || msg.intent) && (
                      <div className="mt-2 pt-2 border-t border-[var(--border)] flex items-center gap-3 text-[10px] text-[var(--fg-muted)] font-mono">
                        {msg.intent && <span>Intent: {msg.intent}</span>}
                        {latency && <span>• {latency}ms</span>}
                      </div>
                    )}

                    {!isUser && txPlan && (
                      <div className="mt-3 w-full">
                        <ShadowDiffCard plan={txPlan} />
                      </div>
                    )}

                    {!isUser && clarCard && (
                      <div className="mt-3 w-full">
                        <ClarificationCard
                          card={clarCard}
                          onRespond={(opts, custom, skip) => {
                            if (skip) handleSend('skip and generate blueprint plan');
                            else handleSend(custom || opts.join(', '));
                          }}
                          onSpeakQuestion={(text) => speak(text, true)}
                        />
                      </div>
                    )}
                  </div>
                </div>
              );
            })
          )}

          {agentBusy && (
            <div className="flex items-center gap-3 p-3 rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border)] max-w-sm text-xs text-indigo-400">
              <div className="w-3.5 h-3.5 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin" />
              <span>Synthesizing response...</span>
              {onStopGeneration && (
                <button
                  type="button"
                  onClick={onStopGeneration}
                  className="ml-auto px-2 py-1 rounded-lg bg-rose-500/15 text-rose-400 border border-rose-500/30 flex items-center gap-1 cursor-pointer"
                >
                  <Square className="w-3 h-3" /> Stop
                </button>
              )}
            </div>
          )}
        </div>

        {/* Input Bar */}
        <div className="p-4 border-t border-[var(--border)] bg-[var(--surface-elevated)]">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            className="flex items-center gap-2"
          >
            {isVoiceSupported && (
              <button
                type="button"
                onClick={() => toggleListening()}
                className={`p-3 rounded-xl border transition cursor-pointer ${
                  isListening
                    ? 'bg-rose-500 text-white border-rose-400'
                    : 'bg-[var(--surface)] border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
                }`}
                title={isListening ? 'Stop listening' : 'Start voice input'}
              >
                {isListening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
              </button>
            )}
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                isListening
                  ? 'Listening to your speech...'
                  : `Message LifeSync (${activeRole} context)...`
              }
              disabled={agentBusy}
              className="flex-1 px-4 py-2.5 rounded-xl bg-[var(--surface)] border border-[var(--border)] text-xs sm:text-sm text-[var(--fg)] placeholder:text-[var(--fg-muted)] focus:border-indigo-500 outline-none"
            />
            {agentBusy && onStopGeneration ? (
              <button
                type="button"
                onClick={onStopGeneration}
                className="px-4 py-2.5 rounded-xl bg-rose-600 text-white font-semibold text-xs flex items-center gap-1.5 cursor-pointer"
              >
                <Square className="w-3.5 h-3.5" /> Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-xs transition cursor-pointer disabled:opacity-40"
              >
                <Send className="w-4 h-4" />
              </button>
            )}
          </form>
        </div>
      </div>
    </div>
  );
};
