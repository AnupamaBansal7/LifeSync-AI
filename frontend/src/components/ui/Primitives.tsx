import React from 'react';
import { AlertCircle, Inbox, Loader2, RefreshCw } from 'lucide-react';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'lg';
  loading?: boolean;
}

export const Button: React.FC<ButtonProps> = ({
  variant = 'primary',
  size = 'md',
  loading = false,
  className = '',
  children,
  disabled,
  ...rest
}) => {
  const base =
    'inline-flex items-center justify-center gap-2 rounded-xl font-medium transition focus-visible:outline-2 focus-visible:outline-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer';
  const sizes = {
    sm: 'px-3 py-1.5 text-xs',
    md: 'px-4 py-2 text-xs sm:text-sm',
    lg: 'px-5 py-2.5 text-sm',
  }[size];
  const variants = {
    primary: 'bg-indigo-600 hover:bg-indigo-500 text-white shadow-sm',
    secondary:
      'bg-[var(--surface-elevated)] hover:opacity-90 border border-[var(--border)] text-[var(--fg)]',
    ghost: 'bg-transparent hover:bg-[var(--surface-elevated)] text-[var(--fg-muted)] hover:text-[var(--fg)]',
    danger: 'bg-rose-600/15 hover:bg-rose-600/25 border border-rose-500/40 text-rose-400',
  }[variant];

  return (
    <button className={`${base} ${sizes} ${variants} ${className}`} disabled={disabled || loading} {...rest}>
      {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
      {children}
    </button>
  );
};

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  elevated?: boolean;
}

export const Card: React.FC<CardProps> = ({ elevated = false, className = '', children, ...rest }) => (
  <div
    className={`rounded-2xl border border-[var(--border)] ${
      elevated ? 'bg-[var(--surface-elevated)]' : 'bg-[var(--surface)]'
    } p-5 ${className}`}
    {...rest}
  >
    {children}
  </div>
);

export interface BadgeProps {
  tone?: 'neutral' | 'primary' | 'success' | 'warning' | 'danger';
  children: React.ReactNode;
  className?: string;
}

export const Badge: React.FC<BadgeProps> = ({ tone = 'neutral', children, className = '' }) => {
  const tones = {
    neutral: 'bg-[var(--surface-elevated)] text-[var(--fg-muted)] border-[var(--border)]',
    primary: 'bg-indigo-500/15 text-indigo-400 border-indigo-500/30',
    success: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    warning: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    danger: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  }[tone];

  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium border ${tones} ${className}`}>
      {children}
    </span>
  );
};

export const SkeletonBlock: React.FC<{ className?: string }> = ({ className = 'h-20 w-full' }) => (
  <div className={`animate-pulse rounded-xl bg-[var(--surface-elevated)] ${className}`} aria-hidden="true" />
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
  icon?: React.ReactNode;
}> = ({ title, description, action, icon }) => (
  <Card className="text-center py-12 flex flex-col items-center justify-center gap-3">
    <div className="p-3 rounded-2xl bg-[var(--surface-elevated)] text-[var(--fg-muted)]">
      {icon || <Inbox className="w-6 h-6" />}
    </div>
    <div className="space-y-1 max-w-md">
      <h3 className="text-sm font-semibold text-[var(--fg)]">{title}</h3>
      <p className="text-xs text-[var(--fg-muted)]">{description}</p>
    </div>
    {action && <div className="pt-2">{action}</div>}
  </Card>
);

export const ErrorState: React.FC<{
  title?: string;
  message: string;
  onRetry?: () => void;
}> = ({ title = 'Something went wrong', message, onRetry }) => (
  <Card className="border-rose-500/30 bg-rose-950/10 py-8 text-center flex flex-col items-center gap-3" role="alert">
    <AlertCircle className="w-6 h-6 text-rose-400" />
    <div className="space-y-1 max-w-md">
      <h3 className="text-sm font-semibold text-rose-300">{title}</h3>
      <p className="text-xs text-[var(--fg-muted)]">{message}</p>
    </div>
    {onRetry && (
      <Button variant="secondary" size="sm" onClick={onRetry}>
        <RefreshCw className="w-3.5 h-3.5" /> Retry
      </Button>
    )}
  </Card>
);

export const ConfirmDialog: React.FC<{
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
}> = ({ open, title, description, confirmLabel = 'Confirm', onConfirm, onCancel }) => {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm" role="dialog" aria-modal="true">
      <Card className="max-w-md w-full space-y-4 shadow-2xl">
        <h3 className="text-base font-semibold text-[var(--fg)]">{title}</h3>
        <p className="text-xs text-[var(--fg-muted)]">{description}</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
          <Button variant="danger" size="sm" onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </Card>
    </div>
  );
};
