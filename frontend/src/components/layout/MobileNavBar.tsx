import React from 'react';
import { NavLink } from 'react-router-dom';
import { CheckCircle2, Inbox, Menu, Sparkles, Sun } from 'lucide-react';

export const MobileNavBar: React.FC<{ onOpenMenu: () => void }> = ({ onOpenMenu }) => {
  const items = [
    { to: '/today', label: 'Today', icon: Sun },
    { to: '/inbox', label: 'Inbox', icon: Inbox },
    { to: '/tasks', label: 'Tasks', icon: CheckCircle2 },
    { to: '/assistant', label: 'Assistant', icon: Sparkles },
  ];

  return (
    <nav
      aria-label="Mobile Bottom Navigation"
      className="md:hidden fixed bottom-0 inset-x-0 z-30 border-t border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-md px-2 py-1.5 flex items-center justify-around"
    >
      {items.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              `flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-[10px] font-medium transition ${
                isActive ? 'text-[var(--primary)]' : 'text-[var(--fg-muted)]'
              }`
            }
          >
            <Icon className="w-4 h-4" />
            <span>{item.label}</span>
          </NavLink>
        );
      })}
      <button
        type="button"
        onClick={onOpenMenu}
        className="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-[10px] font-medium text-[var(--fg-muted)] cursor-pointer"
      >
        <Menu className="w-4 h-4" />
        <span>More</span>
      </button>
    </nav>
  );
};
