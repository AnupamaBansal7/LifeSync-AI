import React from 'react';
import { NavLink } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  Bell,
  BookOpen,
  Calendar,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Flame,
  FolderKanban,
  Inbox,
  Mail,
  PieChart,
  Settings,
  Sparkles,
  Sun,
  Target,
  Timer,
  Workflow,
  X,
} from 'lucide-react';
import type { User } from '../../types';

export type NavTab =
  | 'overview'
  | 'today'
  | 'inbox'
  | 'planner'
  | 'workspace'
  | 'projects'
  | 'assistant'
  | 'agents'
  | 'tasks'
  | 'calendar'
  | 'goals'
  | 'habits'
  | 'focus'
  | 'insights'
  | 'automations'
  | 'memory'
  | 'knowledge'
  | 'email'
  | 'notifications'
  | 'analytics'
  | 'integrations'
  | 'settings';

export const NAV_TAB_TO_PATH: Record<NavTab, string> = {
  overview: '/today',
  today: '/today',
  inbox: '/inbox',
  planner: '/planner',
  tasks: '/tasks',
  workspace: '/projects',
  projects: '/projects',
  goals: '/goals',
  habits: '/habits',
  focus: '/focus',
  insights: '/insights',
  analytics: '/insights',
  assistant: '/assistant',
  knowledge: '/knowledge',
  memory: '/knowledge',
  automations: '/automations',
  settings: '/settings/profile',
  integrations: '/settings/integrations',
  agents: '/settings/ai',
  email: '/email',
  notifications: '/notifications',
  calendar: '/planner',
};

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  user: User | null;
  activeRole: string;
  pendingApprovalsCount: number;
  emailUnreadCount?: number;
  unreadNotificationsCount?: number;
}

interface NavItemDef {
  id: NavTab;
  to: string;
  label: string;
  icon: LucideIcon;
  badge?: number | string;
  badgeColor?: 'amber' | 'indigo' | 'emerald';
}

interface NavGroupDef {
  category: string;
  items: NavItemDef[];
}

export const Sidebar: React.FC<SidebarProps> = ({
  collapsed,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
  user,
  activeRole,
  pendingApprovalsCount,
  emailUnreadCount = 0,
  unreadNotificationsCount = 0,
}) => {
  const navGroups: NavGroupDef[] = [
    {
      category: 'DAILY',
      items: [
        { id: 'today', to: '/today', label: 'Today', icon: Sun },
        { id: 'inbox', to: '/inbox', label: 'Inbox', icon: Inbox },
        { id: 'planner', to: '/planner', label: 'Planner', icon: Calendar },
        { id: 'tasks', to: '/tasks', label: 'Tasks', icon: CheckCircle2 },
      ],
    },
    {
      category: 'GROWTH & WORK',
      items: [
        { id: 'projects', to: '/projects', label: 'Projects', icon: FolderKanban },
        { id: 'goals', to: '/goals', label: 'Goals', icon: Target },
        { id: 'habits', to: '/habits', label: 'Habits', icon: Flame },
        { id: 'focus', to: '/focus', label: 'Focus', icon: Timer },
        { id: 'insights', to: '/insights', label: 'Insights', icon: PieChart },
      ],
    },
    {
      category: 'INTELLIGENCE',
      items: [
        {
          id: 'assistant',
          to: '/assistant',
          label: 'AI Assistant',
          icon: Sparkles,
          badge: pendingApprovalsCount > 0 ? pendingApprovalsCount : undefined,
          badgeColor: 'amber',
        },
        { id: 'knowledge', to: '/knowledge', label: 'Knowledge', icon: BookOpen },
        { id: 'automations', to: '/automations', label: 'Automations', icon: Workflow },
      ],
    },
    {
      category: 'SYSTEM',
      items: [
        {
          id: 'email',
          to: '/email',
          label: 'Email',
          icon: Mail,
          badge: emailUnreadCount > 0 ? emailUnreadCount : undefined,
          badgeColor: 'indigo',
        },
        {
          id: 'notifications',
          to: '/notifications',
          label: 'Alerts',
          icon: Bell,
          badge: unreadNotificationsCount > 0 ? unreadNotificationsCount : undefined,
          badgeColor: 'amber',
        },
        { id: 'settings', to: '/settings/profile', label: 'Settings & Integrations', icon: Settings },
      ],
    },
  ];

  const asideBody = (
    <aside
      aria-label="Primary Workspace Navigation"
      className={`h-full flex flex-col justify-between border-r border-[var(--border)] bg-[var(--surface)] transition-all duration-200 select-none ${
        collapsed ? 'w-20' : 'w-64'
      }`}
    >
      <div className="flex-1 flex flex-col min-h-0">
        <div className="flex items-center justify-between p-4 border-b border-[var(--border)] shrink-0">
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="p-2 rounded-xl bg-indigo-600 text-white shrink-0">
              <Sparkles className="w-5 h-5" />
            </div>
            {!collapsed && (
              <div className="leading-tight truncate">
                <div className="font-semibold text-sm tracking-tight text-[var(--fg)]">LifeSync AI</div>
                <div className="text-[10px] text-[var(--primary)] font-mono uppercase tracking-wider">
                  Intelligence OS 5.0
                </div>
              </div>
            )}
          </div>
          {onCloseMobile ? (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
              className="md:hidden p-1.5 rounded-lg text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          ) : null}
          <button
            type="button"
            onClick={onToggleCollapse}
            className="hidden md:inline-flex p-1.5 rounded-lg text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] transition cursor-pointer"
            aria-label={collapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>
        </div>

        {!collapsed && (
          <div className="px-4 py-2.5 border-b border-[var(--border)] bg-[var(--surface-elevated)]/50 shrink-0">
            <div className="text-[10px] font-mono uppercase tracking-wider text-[var(--fg-muted)] mb-0.5">
              Active Context
            </div>
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
              <span className="text-xs font-semibold capitalize text-[var(--primary)] truncate">
                {activeRole === 'all' ? 'All Responsibilities' : activeRole}
              </span>
            </div>
          </div>
        )}

        <nav className="flex-1 p-2.5 space-y-4 overflow-y-auto">
          {navGroups.map((group, gIdx) => (
            <div key={group.category} className="space-y-1">
              {!collapsed ? (
                <div className="px-3 pt-1 pb-0.5 text-[10px] font-semibold tracking-wider text-[var(--fg-muted)] uppercase">
                  {group.category}
                </div>
              ) : (
                gIdx > 0 && <div className="my-2 border-t border-[var(--border)]" />
              )}

              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.id}
                    to={item.to}
                    onClick={onCloseMobile}
                    title={collapsed ? `${group.category}: ${item.label}` : undefined}
                    className={({ isActive }) =>
                      `relative flex items-center gap-3 px-3 py-2 rounded-xl text-xs transition ${
                        isActive
                          ? 'bg-indigo-600/15 text-[var(--fg)] border border-indigo-500/35 font-semibold'
                          : 'text-[var(--fg-muted)] hover:bg-[var(--surface-elevated)] hover:text-[var(--fg)] border border-transparent'
                      } ${collapsed ? 'justify-center px-0 py-2.5' : ''}`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-[var(--primary)]' : ''}`} />
                        {!collapsed && <span className="truncate">{item.label}</span>}
                        {!collapsed && item.badge !== undefined && (
                          <span
                            className={`ml-auto text-[10px] font-semibold px-1.5 py-0.5 rounded-full border ${
                              item.badgeColor === 'amber'
                                ? 'bg-amber-500/15 text-amber-400 border-amber-500/30'
                                : 'bg-indigo-500/15 text-indigo-400 border-indigo-500/30'
                            }`}
                          >
                            {item.badge}
                          </span>
                        )}
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          ))}
        </nav>
      </div>

      <div className="p-3 border-t border-[var(--border)] shrink-0">
        <NavLink
          to="/settings/profile"
          onClick={onCloseMobile}
          className={`flex items-center gap-3 p-2 rounded-xl hover:bg-[var(--surface-elevated)] transition ${
            collapsed ? 'justify-center' : ''
          }`}
          title="User Profile & Settings"
        >
          <div className="w-8 h-8 rounded-full bg-indigo-600 flex items-center justify-center text-xs font-bold text-white shrink-0">
            {user?.full_name?.charAt(0) || 'U'}
          </div>
          {!collapsed && (
            <div className="truncate text-left">
              <div className="text-xs font-semibold text-[var(--fg)] truncate">
                {user?.full_name || 'LifeSync User'}
              </div>
              <div className="text-[11px] text-[var(--fg-muted)] truncate">{user?.email}</div>
            </div>
          )}
        </NavLink>
      </div>
    </aside>
  );

  return (
    <>
      <div className="hidden md:block shrink-0">{asideBody}</div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 md:hidden flex">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm" onClick={onCloseMobile} />
          <div className="relative z-10 h-full">{asideBody}</div>
        </div>
      )}
    </>
  );
};
