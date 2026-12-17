import React, { useState } from 'react';
import { Sparkles } from 'lucide-react';
import { api } from '../../lib/api';
import { useAuth } from '../providers/AuthProvider';

export const AuthScreen: React.FC = () => {
  const { login, register } = useAuth();
  const [authMode, setAuthMode] = useState<'login' | 'register' | 'forgot' | 'reset'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setSubmitting(true);
    try {
      if (authMode === 'forgot') {
        const res = await api.post('/auth/forgot-password', { email });
        setNotice(res.data.message || 'Password reset instructions issued.');
        if (res.data.reset_token_preview) {
          setResetToken(res.data.reset_token_preview);
          setAuthMode('reset');
        }
        return;
      }
      if (authMode === 'reset') {
        await api.post('/auth/reset-password', { token: resetToken, new_password: password });
        setNotice('Password reset complete. You can sign in now.');
        setAuthMode('login');
        setPassword('');
        return;
      }
      if (authMode === 'register') {
        await register(fullName, email, password);
      } else {
        await login(email, password);
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Authentication failed. Please verify credentials.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-[var(--bg)] text-[var(--fg)]">
      <div className="w-full max-w-md rounded-2xl bg-[var(--surface)] border border-[var(--border)] p-8 shadow-xl">
        <div className="flex items-center gap-3 mb-6">
          <div className="p-2.5 rounded-xl bg-indigo-600 text-white">
            <Sparkles className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-[var(--fg)]">LifeSync AI</h1>
            <p className="text-xs text-[var(--primary)] font-mono">Adaptive Personal Intelligence OS</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {authMode === 'register' && (
            <div>
              <label className="block text-xs font-medium text-[var(--fg-muted)] mb-1">Full Name</label>
              <input
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="e.g. Anupama Bansal"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg)] outline-none"
              />
            </div>
          )}

          {(authMode === 'login' || authMode === 'register' || authMode === 'forgot') && (
            <div>
              <label className="block text-xs font-medium text-[var(--fg-muted)] mb-1">Email</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@domain.com"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg)] outline-none"
              />
            </div>
          )}

          {authMode === 'reset' && (
            <div>
              <label className="block text-xs font-medium text-[var(--fg-muted)] mb-1">Reset Token</label>
              <input
                required
                value={resetToken}
                onChange={(e) => setResetToken(e.target.value)}
                placeholder="Paste reset token"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg)] outline-none font-mono"
              />
            </div>
          )}

          {(authMode === 'login' || authMode === 'register' || authMode === 'reset') && (
            <div>
              <label className="block text-xs font-medium text-[var(--fg-muted)] mb-1">
                {authMode === 'reset' ? 'New Password' : 'Password'}
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] text-xs text-[var(--fg)] outline-none"
              />
            </div>
          )}

          {notice && (
            <div className="p-3 rounded-xl bg-emerald-950/30 border border-emerald-500/40 text-emerald-400 text-xs">
              {notice}
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-rose-950/30 border border-rose-500/40 text-rose-400 text-xs">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 font-semibold text-xs text-white transition cursor-pointer disabled:opacity-50"
          >
            {submitting
              ? 'Processing...'
              : authMode === 'register'
              ? 'Create LifeSync OS Account'
              : authMode === 'forgot'
              ? 'Send Password Reset'
              : authMode === 'reset'
              ? 'Update Password'
              : 'Sign In to LifeSync'}
          </button>
        </form>

        <div className="mt-4 flex flex-col gap-2 text-center">
          <button
            type="button"
            onClick={() => {
              setAuthMode(authMode === 'register' ? 'login' : 'register');
              setError('');
              setNotice('');
            }}
            className="text-xs text-[var(--fg-muted)] hover:text-[var(--primary)] transition cursor-pointer"
          >
            {authMode === 'register' ? 'Already registered? Sign in' : "Don't have an account? Set up your OS"}
          </button>
          <button
            type="button"
            onClick={() => {
              setAuthMode(authMode === 'forgot' ? 'login' : 'forgot');
              setError('');
              setNotice('');
            }}
            className="text-xs text-[var(--fg-muted)] hover:text-[var(--primary)] transition cursor-pointer"
          >
            {authMode === 'forgot' || authMode === 'reset' ? 'Back to Sign In' : 'Forgot password?'}
          </button>
        </div>
      </div>
    </div>
  );
};
