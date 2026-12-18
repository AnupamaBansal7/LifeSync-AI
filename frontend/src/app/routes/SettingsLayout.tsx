import React from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { Bot, Shield, Sliders, User, Zap, Lock } from 'lucide-react';

const SETTINGS_TABS = [
  { to: '/settings/profile', label: 'Profile & Hours', icon: User },
  { to: '/settings/preferences', label: 'Preferences & Theme', icon: Sliders },
  { to: '/settings/security', label: 'Security & Sessions', icon: Lock },
  { to: '/settings/integrations', label: 'Integrations', icon: Zap },
  { to: '/settings/ai', label: 'AI & Agents (Advanced)', icon: Bot },
  { to: '/settings/privacy', label: 'Privacy & Export', icon: Shield },
];

export const SettingsLayout: React.FC = () => (
  <div className="space-y-6">
    <nav
      aria-label="Settings Sections"
      className="flex items-center gap-2 overflow-x-auto pb-2 border-b border-[var(--border)]"
    >
      {SETTINGS_TABS.map((t) => {
        const Icon = t.icon;
        return (
          <NavLink
            key={t.to}
            to={t.to}
            className={({ isActive }) =>
              `flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap transition ${
                isActive
                  ? 'bg-indigo-600/15 text-[var(--primary)] border border-indigo-500/30'
                  : 'text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-elevated)] border border-transparent'
              }`
            }
          >
            <Icon className="w-3.5 h-3.5" />
            <span>{t.label}</span>
          </NavLink>
        );
      })}
    </nav>
    <Outlet />
  </div>
);
