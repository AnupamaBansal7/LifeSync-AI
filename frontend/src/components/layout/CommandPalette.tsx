import React, { useEffect, useState } from 'react';
import {
  Bell,
  BookOpen,
  Calendar,
  CheckCircle2,
  Compass,
  Flame,
  FolderKanban,
  Inbox,
  Mail,
  PieChart,
  Plus,
  Search,
  Settings,
  Sparkles,
  Sun,
  Target,
  Timer,
  Workflow,
  X,
} from 'lucide-react';
import type { NavTab } from './Sidebar';

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
  onSelectTab: (tab: NavTab) => void;
  onSelectRole: (role: string) => void;
  onOpenQuickCapture?: () => void;
  availableRoles: string[];
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  isOpen,
  onClose,
  onSelectTab,
  onSelectRole,
  onOpenQuickCapture,
  availableRoles,
}) => {
  const [query, setQuery] = useState('');

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && isOpen) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const actions = [
    ...(onOpenQuickCapture
      ? [{ label: 'Quick Capture to Universal Inbox', icon: Plus, action: onOpenQuickCapture }]
      : []),
    { label: 'Go to Today', icon: Sun, action: () => onSelectTab('today') },
    { label: 'Open Universal Inbox', icon: Inbox, action: () => onSelectTab('inbox') },
    { label: 'Open Adaptive Planner', icon: Calendar, action: () => onSelectTab('planner') },
    { label: 'View Tasks & Kanban', icon: CheckCircle2, action: () => onSelectTab('tasks') },
    { label: 'Open Projects Workspace', icon: FolderKanban, action: () => onSelectTab('projects') },
    { label: 'View Goals & Milestones', icon: Target, action: () => onSelectTab('goals') },
    { label: 'Check Habits & Streaks', icon: Flame, action: () => onSelectTab('habits') },
    { label: 'Start Focus Session', icon: Timer, action: () => onSelectTab('focus') },
    { label: 'View Insights & Weekly Reviews', icon: PieChart, action: () => onSelectTab('insights') },
    { label: 'Chat with AI Assistant', icon: Sparkles, action: () => onSelectTab('assistant') },
    { label: 'Search Knowledge & Memory', icon: BookOpen, action: () => onSelectTab('knowledge') },
    { label: 'Manage Automations & Workflows', icon: Workflow, action: () => onSelectTab('automations') },
    { label: 'Open Email Workspace', icon: Mail, action: () => onSelectTab('email') },
    { label: 'View Notifications', icon: Bell, action: () => onSelectTab('notifications') },
    { label: 'Settings & Integrations', icon: Settings, action: () => onSelectTab('settings') },
    { label: 'Advanced AI Agent Settings', icon: Settings, action: () => onSelectTab('agents') },
  ];

  const roleActions = availableRoles.map((r) => ({
    label: `Switch context to ${r.toUpperCase()}`,
    icon: Compass,
    action: () => onSelectRole(r),
  }));

  const allItems = [...actions, ...roleActions];
  const filtered = allItems.filter((item) => item.label.toLowerCase().includes(query.toLowerCase()));

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-20 px-4 bg-black/60 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Command Palette"
    >
      <div className="w-full max-w-xl rounded-2xl bg-[var(--surface)] border border-[var(--border)] shadow-2xl overflow-hidden flex flex-col">
        <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--border)]">
          <Search className="w-4 h-4 text-[var(--primary)] shrink-0" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Type a command or jump to workspace..."
            className="w-full bg-transparent text-sm text-[var(--fg)] placeholder-[var(--fg-muted)] outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close command palette"
            className="p-1 rounded-lg text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="max-h-80 overflow-y-auto p-2 space-y-1">
          {filtered.length === 0 ? (
            <p className="text-xs text-[var(--fg-muted)] text-center py-6">No matching actions found.</p>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon;
              return (
                <button
                  type="button"
                  key={idx}
                  onClick={() => {
                    item.action();
                    onClose();
                  }}
                  className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-xs text-[var(--fg)] hover:bg-indigo-600/15 transition text-left cursor-pointer"
                >
                  <Icon className="w-4 h-4 text-[var(--primary)] shrink-0" />
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};
