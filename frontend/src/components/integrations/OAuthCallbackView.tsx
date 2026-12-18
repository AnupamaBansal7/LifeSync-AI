import React, { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';

import { api } from '../../lib/api';

export const OAuthCallbackView: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const submittedRef = useRef(false);

  const [status, setStatus] = useState<'exchanging' | 'success' | 'error'>('exchanging');
  const [message, setMessage] = useState('Completing secure OAuth authorization...');

  useEffect(() => {
    if (submittedRef.current) return;
    submittedRef.current = true;

    const oauthError = searchParams.get('error');
    const code = searchParams.get('code');
    const state = searchParams.get('state');
    const service = sessionStorage.getItem('oauth_pending_service') || 'google';

    if (oauthError) {
      setStatus('error');
      setMessage(`OAuth authorization was denied or failed: ${oauthError}`);
      return;
    }

    if (!code) {
      setStatus('error');
      setMessage('Missing authorization code in OAuth callback URL.');
      return;
    }

    const completeExchange = async () => {
      try {
        await api.post(`/integrations/${service}/callback`, { code, state });
        sessionStorage.removeItem('oauth_pending_service');
        await qc.invalidateQueries();
        setStatus('success');
        setMessage(`Connected ${service === 'microsoft' ? 'Microsoft Outlook' : 'Google Workspace & Gmail'}! Redirecting...`);
        setTimeout(() => navigate('/settings/integrations', { replace: true }), 1200);
      } catch (err: any) {
        setStatus('error');
        setMessage(
          err?.response?.data?.detail ||
            'Failed to complete OAuth token exchange. Ensure client credentials and redirect URI match.'
        );
      }
    };

    void completeExchange();
  }, [navigate, qc, searchParams]);

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="w-full max-w-md rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xl text-center space-y-4">
        <div className="flex justify-center">
          {status === 'exchanging' && <Loader2 className="w-10 h-10 text-indigo-400 animate-spin" />}
          {status === 'success' && <CheckCircle2 className="w-10 h-10 text-emerald-400" />}
          {status === 'error' && <AlertCircle className="w-10 h-10 text-rose-400" />}
        </div>
        <h2 className="text-base font-semibold text-[var(--fg)]">
          {status === 'exchanging'
            ? 'Connecting Integration...'
            : status === 'success'
            ? 'Integration Connected'
            : 'OAuth Connection Failed'}
        </h2>
        <p className="text-xs text-[var(--fg-muted)] leading-relaxed">{message}</p>
        {status === 'error' && (
          <button
            onClick={() => navigate('/settings/integrations', { replace: true })}
            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition"
          >
            Back to Integrations
          </button>
        )}
      </div>
    </div>
  );
};
