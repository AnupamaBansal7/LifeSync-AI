import React, { useState } from 'react';
import {
  Bell,
  Command,
  Compass,
  LogOut,
  Menu,
  Moon,
  Plus,
  Search,
  Sparkles,
  Sun,
} from 'lucide-react';
import type { Notification, Role, User } from '../../types';

interface NavbarProps {
  user: User | null;
  rolesCatalog: Role[];
  activeRole: string;
  onSelectRole: (role: string) => void;
  onOpenCommandPalette: () => void;
  onOpenQuickCapture?: () => void;
  onOpenMobileMenu?: () => void;
  onOpenAssistant: () => void;
  onLogout: () => void;
  notifications: Notification[];
  onMarkNotificationRead: (id: string) => void;
  theme: 'dark' | 'light';
  onToggleTheme: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  user,
  rolesCatalog,
  activeRole,
  onSelectRole,
  onOpenCommandPalette,
  onOpenQuickCapture,
  onOpenMobileMenu,
  onOpenAssistant,
  onLogout,
  notifications,
  onMarkNotificationRead,
  theme,
  onToggleTheme,
}) => {
  const [showRoleMenu, setShowRoleMenu] = useState(false);
  const [showNotifMenu, setShowNotifMenu] = useState(false);

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  const userRoleSlugs = user?.roles?.map((r) => r.role?.slug || r.role_id) || [];
  const availableRoles = rolesCatalog.filter(
    (rc) => userRoleSlugs.includes(rc.slug) || rc.slug === 'personal'
  );

  return (
    <header className="h-14 border-b border-[var(--border)] bg-[var(--surface)]/90 backdrop-blur-md px-4 sm:px-6 flex items-center justify-between sticky top-0 z-20 select-none">
      <div className="flex items-center gap-2 sm:gap-3">
        {onOpenMobileMenu && (
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
            className="md:hidden p-2 rounded-xl text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] cursor-pointer"
          >
            <Menu className="w-4 h-4" />
          </button>
        )}

        <button
          type="button"
          onClick={onOpenCommandPalette}
          className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg-muted)] hover:text-[var(--fg)] transition cursor-pointer"
        >
          <Search className="w-3.5 h-3.5 text-[var(--primary)]" />
          <span className="hidden sm:inline">Search or jump...</span>
          <kbd className="hidden md:inline-flex items-center gap-0.5 px-1.5 py-0.5 text-[10px] font-mono rounded bg-[var(--surface)] border border-[var(--border)] text-[var(--fg-muted)]">
            <Command className="w-2.5 h-2.5" /> K
          </kbd>
        </button>

        {onOpenQuickCapture && (
          <button
            type="button"
            onClick={onOpenQuickCapture}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600/15 hover:bg-indigo-600/25 border border-indigo-500/30 text-xs font-medium text-[var(--primary)] transition cursor-pointer"
            title="Quick Capture (Ctrl+Shift+M)"
          >
            <Plus className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Capture</span>
          </button>
        )}
      </div>

      <div className="flex items-center gap-2 sm:gap-3">
        <div className="relative">
          <button
            type="button"
            onClick={() => setShowRoleMenu(!showRoleMenu)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs font-medium text-[var(--fg)] transition cursor-pointer"
          >
            <Compass className="w-3.5 h-3.5 text-[var(--primary)]" />
            <span className="capitalize">{activeRole === 'all' ? 'All Roles' : activeRole}</span>
          </button>

          {showRoleMenu && (
            <div className="absolute right-0 mt-2 w-52 rounded-2xl bg-[var(--surface)] border border-[var(--border)] shadow-xl p-2 z-50">
              <div className="px-2 py-1 text-[10px] font-mono uppercase tracking-wider text-[var(--fg-muted)] border-b border-[var(--border)] mb-1">
                Life Context
              </div>
              <button
                type="button"
                onClick={() => {
                  onSelectRole('all');
                  setShowRoleMenu(false);
                }}
                className={`w-full text-left px-3 py-2 rounded-xl text-xs transition cursor-pointer flex items-center justify-between ${
                  activeRole === 'all'
                    ? 'bg-indigo-600/15 text-[var(--primary)] font-semibold'
                    : 'text-[var(--fg-muted)] hover:bg-[var(--surface-elevated)]'
                }`}
              >
                <span>All Contexts</span>
              </button>
              {availableRoles.map((r) => (
                <button
                  type="button"
                  key={r.slug}
                  onClick={() => {
                    onSelectRole(r.slug);
                    setShowRoleMenu(false);
                  }}
                  className={`w-full text-left px-3 py-2 rounded-xl text-xs transition cursor-pointer flex items-center justify-between ${
                    activeRole === r.slug
                      ? 'bg-indigo-600/15 text-[var(--primary)] font-semibold'
                      : 'text-[var(--fg-muted)] hover:bg-[var(--surface-elevated)]'
                  }`}
                >
                  <span className="capitalize">{r.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onOpenAssistant}
          className="hidden sm:flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition cursor-pointer"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Assistant</span>
        </button>

        <div className="relative">
          <button
            type="button"
            onClick={() => setShowNotifMenu(!showNotifMenu)}
            className="relative p-2 rounded-xl text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] transition cursor-pointer"
            aria-label="Notifications"
          >
            <Bell className="w-4 h-4" />
            {unreadCount > 0 && (
              <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-rose-500" />
            )}
          </button>

          {showNotifMenu && (
            <div className="absolute right-0 mt-2 w-80 rounded-2xl bg-[var(--surface)] border border-[var(--border)] shadow-xl p-3 z-50">
              <div className="flex items-center justify-between pb-2 border-b border-[var(--border)] mb-2">
                <span className="text-xs font-semibold text-[var(--fg)]">Notifications</span>
                <span className="text-[10px] text-[var(--fg-muted)]">{unreadCount} unread</span>
              </div>
              <div className="max-h-72 overflow-y-auto space-y-2">
                {notifications.length === 0 ? (
                  <p className="text-xs text-[var(--fg-muted)] text-center py-4">No notifications yet.</p>
                ) : (
                  notifications.map((n) => (
                    <button
                      type="button"
                      key={n.id}
                      onClick={() => onMarkNotificationRead(n.id)}
                      className={`w-full p-2.5 rounded-xl border text-left text-xs transition cursor-pointer ${
                        n.is_read
                          ? 'bg-[var(--surface-elevated)]/40 border-[var(--border)] text-[var(--fg-muted)]'
                          : 'bg-indigo-600/10 border-indigo-500/30 text-[var(--fg)]'
                      }`}
                    >
                      <div className="font-semibold text-xs text-[var(--primary)]">{n.title}</div>
                      <div className="text-[11px] opacity-80 mt-0.5 line-clamp-2">{n.message}</div>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onToggleTheme}
          className="p-2 rounded-xl text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] transition cursor-pointer"
          aria-label={`Switch to ${theme === 'dark' ? 'Light' : 'Dark'} mode`}
        >
          {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>

        <button
          type="button"
          onClick={onLogout}
          className="p-2 rounded-xl text-[var(--fg-muted)] hover:text-rose-400 hover:bg-rose-950/20 transition cursor-pointer"
          aria-label="Sign Out"
        >
          <LogOut className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
};
