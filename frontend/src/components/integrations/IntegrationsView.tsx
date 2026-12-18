import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  GitBranch,
  HardDrive,
  Layers,
  Mail,
  Power,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import confetti from 'canvas-confetti';

import { api } from '../../lib/api';

interface IntegrationRecord {
  id?: string;
  service: string;
  name: string;
  category: string;
  description: string;
  status: 'connected' | 'disconnected' | 'error';
  account_email?: string;
  scopes: string[];
  last_synced_at?: string;
  details: string;
  auth_url?: string;
  oauth_configured?: boolean;
  supports_token_connect?: boolean;
}

export const IntegrationsView: React.FC = () => {
  const [integrations, setIntegrations] = useState<IntegrationRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncingService, setSyncingService] = useState<string | null>(null);
  const [connectingService, setConnectingService] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ text: string; type: 'success' | 'error' } | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState('');

  // Connect / Setup Dialog State
  const [connectModalService, setConnectModalService] = useState<IntegrationRecord | null>(null);
  const [accessTokenInput, setAccessTokenInput] = useState('');
  const [oauthSetupModal, setOauthSetupModal] = useState<IntegrationRecord | null>(null);
  const [modalError, setModalError] = useState<string | null>(null);
  const [githubConnectTab, setGithubConnectTab] = useState<'username' | 'token'>('username');
  const [githubUsernameInput, setGithubUsernameInput] = useState('');
  const [googleConnectTab, setGoogleConnectTab] = useState<'app_password' | 'oauth'>('app_password');
  const [gmailEmail, setGmailEmail] = useState('');
  const [gmailAppPassword, setGmailAppPassword] = useState('');
  const [googleCalendarIcsUrl, setGoogleCalendarIcsUrl] = useState('');
  const [oauthClientId, setOauthClientId] = useState('');
  const [oauthClientSecret, setOauthClientSecret] = useState('');
  const [aiConfigModal, setAiConfigModal] = useState<boolean>(false);
  const [aiProviderType, setAiProviderType] = useState<'ollama_local' | 'openai_compatible'>('ollama_local');
  const [aiBaseUrl, setAiBaseUrl] = useState('http://localhost:11434/v1');
  const [aiApiKey, setAiApiKey] = useState('');
  const [aiModel, setAiModel] = useState('llama3.2:1b');

  const fetchIntegrations = async () => {
    try {
      setLoading(true);
      const res = await api.get('/integrations');
      setIntegrations(res.data);
    } catch (err) {
      console.error('Failed to fetch integrations:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchIntegrations();
  }, []);

  const handleSync = async (service: string) => {
    try {
      setSyncingService(service);
      const res = await api.post(`/integrations/${service}/sync`);
      await fetchIntegrations();
      showNotice(res.data.detail || `Synced ${service} successfully!`, 'success');
    } catch (err: any) {
      showNotice(err.response?.data?.detail || `Failed to sync ${service}`, 'error');
    } finally {
      setSyncingService(null);
    }
  };

  const handleDisconnect = async (service: string) => {
    try {
      await api.post(`/integrations/${service}/disconnect`);
      await fetchIntegrations();
      showNotice(`Disconnected ${service} integration.`, 'success');
    } catch (err: any) {
      showNotice(err.response?.data?.detail || `Failed to disconnect ${service}`, 'error');
    }
  };

  const handleVerify = async (service: string) => {
    try {
      setSyncingService(service);
      await api.post(`/integrations/${service}/verify`);
      await fetchIntegrations();
      showNotice(`Verified ${service} live connection.`, 'success');
    } catch (err: any) {
      showNotice(err.response?.data?.detail || `Verification failed for ${service}`, 'error');
    } finally {
      setSyncingService(null);
    }
  };

  const handleConnect = async (service: string) => {
    const item = integrations.find((i) => i.service === service);
    if (!item) return;

    if (service === 'ollama' || service === 'openai_compatible') {
      setModalError(null);
      if (service === 'ollama') {
        setAiProviderType('ollama_local');
        setAiBaseUrl('http://localhost:11434/v1');
        setAiModel('llama3.2:1b');
      } else {
        setAiProviderType('openai_compatible');
        setAiBaseUrl('https://api.groq.com/openai/v1');
        setAiModel('llama-3.3-70b-versatile');
      }
      setAiApiKey('');
      setAiConfigModal(true);
      return;
    }

    if (service === 'google' || service === 'microsoft' || item.oauth_configured) {
      try {
        setConnectingService(service);
        const res = await api.post(`/integrations/${service}/auth-url`);
        if (res.data.auth_url) {
          sessionStorage.setItem('oauth_pending_service', service);
          window.location.assign(res.data.auth_url);
          return;
        }
        showNotice(`No authorization URL returned for ${item.name}.`, 'error');
      } catch (err: any) {
        if (item.supports_token_connect) {
          setModalError(null);
          setAccessTokenInput('');
          setGithubUsernameInput('');
          setConnectModalService(item);
        } else {
          setModalError(null);
          setGoogleConnectTab(service === 'google' ? 'app_password' : 'oauth');
          setOauthClientId('');
          setOauthClientSecret('');
          setOauthSetupModal(item);
        }
      } finally {
        setConnectingService(null);
      }
      return;
    }

    if (item.supports_token_connect) {
      setModalError(null);
      setAccessTokenInput('');
      setGithubUsernameInput('');
      setConnectModalService(item);
    } else {
      setModalError(null);
      setOauthSetupModal(item);
    }
  };

  const handleConnectGoogleAppPassword = async () => {
    setModalError(null);
    if (!gmailEmail.trim() || !gmailAppPassword.trim()) {
      setModalError('Enter both your Gmail address and 16-character Google App Password (Google permanently disables regular account passwords for IMAP/SMTP).');
      return;
    }
    try {
      setConnectingService('google');
      await api.post('/integrations/google/connect-app-password', {
        email: gmailEmail.trim(),
        app_password: gmailAppPassword.trim(),
        calendar_ics_url: googleCalendarIcsUrl.trim() || null,
      });
      confetti({ particleCount: 50, spread: 60, origin: { y: 0.6 } });
      showNotice('Gmail verified & connected via App Password!', 'success');
      setOauthSetupModal(null);
      setGmailAppPassword('');
      await fetchIntegrations();
    } catch (err: any) {
      setModalError(err.response?.data?.detail || 'Gmail App Password verification failed.');
    } finally {
      setConnectingService(null);
    }
  };

  const handleSaveAndLaunchOAuth = async () => {
    if (!oauthSetupModal) return;
    setModalError(null);
    if (!oauthClientId.trim() || !oauthClientSecret.trim()) {
      setModalError('Enter both OAuth Client ID and Client Secret.');
      return;
    }
    try {
      setConnectingService(oauthSetupModal.service);
      const res = await api.post(`/integrations/${oauthSetupModal.service}/configure-oauth`, {
        client_id: oauthClientId.trim(),
        client_secret: oauthClientSecret.trim(),
        redirect_uri: `${window.location.origin}/integrations/callback`,
      });
      if (res.data.auth_url) {
        sessionStorage.setItem('oauth_pending_service', oauthSetupModal.service);
        window.location.assign(res.data.auth_url);
      }
    } catch (err: any) {
      setModalError(err.response?.data?.detail || 'Failed to save OAuth configuration.');
      setConnectingService(null);
    }
  };

  const handleConfigureAIProvider = async () => {
    setModalError(null);
    try {
      setConnectingService(aiProviderType === 'ollama_local' ? 'ollama' : 'openai_compatible');
      await api.post('/integrations/ai-provider/configure', {
        provider: aiProviderType,
        base_url: aiBaseUrl.trim() || null,
        api_key: aiProviderType === 'openai_compatible' ? aiApiKey.trim() : null,
        chat_model: aiModel.trim() || null,
      });
      confetti({ particleCount: 40, spread: 50, origin: { y: 0.6 } });
      showNotice(`AI provider verified and active (${aiModel})!`, 'success');
      setAiConfigModal(false);
      await fetchIntegrations();
    } catch (err: any) {
      setModalError(err.response?.data?.detail || 'AI provider verification failed.');
    } finally {
      setConnectingService(null);
    }
  };

  const handleExecuteTokenConnect = async () => {
    if (!connectModalService) return;
    setModalError(null);

    if (connectModalService.service === 'github' && githubConnectTab === 'username') {
      const uname = githubUsernameInput.trim().replace(/^@/, '');
      if (!uname) {
        setModalError('Enter your GitHub username (e.g. octocat).');
        return;
      }
      try {
        setConnectingService('github');
        await api.post('/integrations/github/connect-username', { username: uname });
        confetti({ particleCount: 50, spread: 60, origin: { y: 0.6 } });
        showNotice(`Connected public GitHub profile @${uname}!`, 'success');
        setConnectModalService(null);
        setGithubUsernameInput('');
        await fetchIntegrations();
      } catch (err: any) {
        setModalError(err.response?.data?.detail || 'Could not find that GitHub username.');
      } finally {
        setConnectingService(null);
      }
      return;
    }

    const trimmed = accessTokenInput.trim();
    if (trimmed.length < 10) {
      setModalError('Please enter a valid API token or secret.');
      return;
    }
    try {
      setConnectingService(connectModalService.service);
      await api.post(`/integrations/${connectModalService.service}/connect-token`, {
        token: trimmed,
      });
      confetti({ particleCount: 50, spread: 60, origin: { y: 0.6 } });
      showNotice(`Verified & connected ${connectModalService.name}!`, 'success');
      setConnectModalService(null);
      setAccessTokenInput('');
      await fetchIntegrations();
    } catch (err: any) {
      setModalError(err.response?.data?.detail || `Failed to verify ${connectModalService.name} token.`);
    } finally {
      setConnectingService(null);
    }
  };

  const showNotice = (text: string, type: 'success' | 'error') => {
    setNotice({ text, type });
    setTimeout(() => setNotice(null), 4000);
  };

  const getServiceIcon = (service: string) => {
    switch (service) {
      case 'google':
        return Mail;
      case 'ollama':
        return Sparkles;
      case 'openai_compatible':
        return Zap;
      case 'github':
        return GitBranch;
      case 'notion':
        return Layers;
      default:
        return HardDrive;
    }
  };

  const categories = ['all', 'Communication & Calendar', 'AI Engine', 'Developer Tools', 'Knowledge Base'];

  const filteredIntegrations = integrations.filter((item) => {
    const matchesCat = selectedCategory === 'all' || item.category === selectedCategory;
    const matchesSearch =
      item.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.description.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.service.toLowerCase().includes(searchQuery.toLowerCase());
    return matchesCat && matchesSearch;
  });

  return (
    <div className="space-y-6 pb-12 select-none">
      {/* Header */}
      <div className="pb-4 border-b border-slate-800/80 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-indigo-400 font-semibold text-xs uppercase tracking-wider mb-1">
            <Zap className="w-4 h-4" /> Real Ecosystem Connectors
          </div>
          <h2 className="text-xl sm:text-2xl font-bold text-white">Integrations & Data Pipes</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Connect external services to empower your multi-agent operating system with real email, calendar, and AI engines.
          </p>
        </div>

        <button
          onClick={fetchIntegrations}
          disabled={loading}
          className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs text-slate-300 font-medium transition"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh Status
        </button>
      </div>

      {/* Notice Banner */}
      {notice && (
        <div
          className={`p-3 rounded-2xl text-xs flex items-center justify-between transition-all ${
            notice.type === 'success'
              ? 'bg-emerald-950/40 border border-emerald-500/40 text-emerald-300'
              : 'bg-rose-950/40 border border-rose-500/40 text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2">
            {notice.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 text-rose-400 flex-shrink-0" />
            )}
            <span>{notice.text}</span>
          </div>
          <button onClick={() => setNotice(null)} className="text-slate-400 hover:text-slate-200">
            ×
          </button>
        </div>
      )}

      {/* Search & Category Filter */}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
        <div className="flex items-center gap-2 overflow-x-auto no-scrollbar pb-1 sm:pb-0">
          {categories.map((cat) => (
            <button
              key={cat}
              onClick={() => setSelectedCategory(cat)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap transition capitalize ${
                selectedCategory === cat
                  ? 'bg-indigo-600 text-white shadow-md shadow-indigo-600/30'
                  : 'bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
            >
              {cat === 'all' ? 'All Services' : cat}
            </button>
          ))}
        </div>

        <div className="relative min-w-[220px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-500" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search integrations..."
            className="w-full pl-9 pr-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-200 placeholder-slate-500 outline-none focus:border-indigo-500/50"
          />
        </div>
      </div>

      {/* Integrations Grid */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-56 rounded-3xl bg-slate-900/40 border border-slate-800 animate-pulse" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredIntegrations.map((item) => {
            const Icon = getServiceIcon(item.service);
            const isConnected = item.status === 'connected';
            const isSyncing = syncingService === item.service;
            const isConnecting = connectingService === item.service;

            return (
              <div
                key={item.service}
                className="flex flex-col justify-between p-5 rounded-3xl bg-slate-900/60 border border-slate-800/80 hover:border-slate-700/80 transition-all backdrop-blur-xl group shadow-lg"
              >
                <div>
                  <div className="flex items-start justify-between gap-3 mb-3">
                    <div className="p-3 rounded-2xl bg-indigo-600/10 border border-indigo-500/20 text-indigo-400 group-hover:scale-105 transition-transform">
                      <Icon className="w-6 h-6" />
                    </div>
                    <span
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-semibold uppercase tracking-wider ${
                        isConnected
                          ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/30'
                          : 'bg-slate-800/80 text-slate-400 border border-slate-700/60'
                      }`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          isConnected ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'
                        }`}
                      />
                      {item.status}
                    </span>
                  </div>

                  <h3 className="font-bold text-sm text-white group-hover:text-indigo-300 transition">
                    {item.name}
                  </h3>
                  <div className="text-[10px] text-indigo-400/80 font-medium mb-2">{item.category}</div>
                  <p className="text-xs text-slate-400 leading-relaxed line-clamp-2 mb-3">
                    {item.description}
                  </p>

                  {/* Connected Details */}
                  {isConnected && (
                    <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-1 mb-3 text-[11px]">
                      {item.account_email && (
                        <div className="flex items-center justify-between text-slate-300">
                          <span className="text-slate-500 text-[10px]">Account:</span>
                          <span className="font-mono truncate max-w-[170px]">{item.account_email}</span>
                        </div>
                      )}
                      {item.last_synced_at && (
                        <div className="flex items-center justify-between text-slate-400 text-[10px]">
                          <span>Last Synced:</span>
                          <span className="font-mono">{new Date(item.last_synced_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                        </div>
                      )}
                      {item.scopes && item.scopes.length > 0 && (
                        <div className="text-[10px] text-slate-500 truncate">
                          Scopes: {item.scopes.join(', ')}
                        </div>
                      )}
                    </div>
                  )}

                  {!isConnected && (
                    <p className="text-[11px] text-slate-500 italic mb-3">
                      {item.details}
                    </p>
                  )}
                </div>

                {/* Card Actions */}
                <div className="pt-3 border-t border-slate-800/60 flex items-center justify-between gap-2">
                  {isConnected ? (
                    item.service === 'ollama' || item.service === 'openai_compatible' ? (
                      <>
                        <button
                          onClick={() => handleVerify(item.service)}
                          disabled={isSyncing}
                          className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700/80 text-xs font-semibold text-slate-200 transition disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
                          {isSyncing ? 'Testing...' : 'Verify'}
                        </button>
                        <button
                          onClick={() => handleConnect(item.service)}
                          className="px-3 py-2 rounded-xl bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/30 text-xs font-semibold transition"
                        >
                          Configure
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          onClick={() => handleSync(item.service)}
                          disabled={isSyncing}
                          className="flex-1 flex items-center justify-center gap-1.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700/80 text-xs font-semibold text-slate-200 transition disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
                          {isSyncing ? 'Syncing...' : 'Sync Now'}
                        </button>
                        <button
                          onClick={() => handleVerify(item.service)}
                          disabled={isSyncing}
                          className="px-2.5 py-2 rounded-xl bg-slate-800/70 hover:bg-slate-700/80 text-slate-300 text-xs font-semibold transition disabled:opacity-50"
                          title="Verify Live Connection"
                        >
                          Test
                        </button>
                        <button
                          onClick={() => handleDisconnect(item.service)}
                          className="px-3 py-2 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/30 text-xs font-semibold transition"
                          title="Disconnect Integration"
                        >
                          Disconnect
                        </button>
                      </>
                    )
                  ) : (
                    <button
                      onClick={() => handleConnect(item.service)}
                      disabled={isConnecting || isSyncing}
                      className="w-full flex items-center justify-center gap-2 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white shadow-md shadow-indigo-600/30 transition disabled:opacity-50"
                    >
                      <Power className="w-3.5 h-3.5" />
                      {isConnecting || isSyncing ? 'Connecting...' : 'Connect Service'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Real API Token / Integration Secret Modal (GitHub / Notion) */}
      {connectModalService && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-3xl bg-slate-900 border border-slate-800 p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-indigo-600/20 border border-indigo-500/30 text-indigo-400">
                  <Zap className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-white">Connect {connectModalService.name}</h3>
                  <span className="text-[10px] text-indigo-400 font-mono">{connectModalService.service}</span>
                </div>
              </div>
              <button
                onClick={() => setConnectModalService(null)}
                className="text-slate-400 hover:text-slate-200"
              >
                ×
              </button>
            </div>

            <p className="text-xs text-slate-300 leading-relaxed">
              {connectModalService.description}
            </p>

            {connectModalService.service === 'github' && (
              <div className="flex gap-2 p-1 rounded-xl bg-slate-950 border border-slate-800 text-xs">
                <button
                  onClick={() => { setGithubConnectTab('username'); setModalError(null); }}
                  className={`flex-1 py-1.5 rounded-lg font-semibold transition ${
                    githubConnectTab === 'username' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  GitHub Username (Public)
                </button>
                <button
                  onClick={() => { setGithubConnectTab('token'); setModalError(null); }}
                  className={`flex-1 py-1.5 rounded-lg font-semibold transition ${
                    githubConnectTab === 'token' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  Personal Access Token
                </button>
              </div>
            )}

            {connectModalService.service === 'github' && githubConnectTab === 'username' ? (
              <div className="space-y-1.5">
                <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  GitHub Username (No Password Needed)
                </label>
                <input
                  type="text"
                  value={githubUsernameInput}
                  onChange={(e) => { setGithubUsernameInput(e.target.value); setModalError(null); }}
                  placeholder="e.g. AnupamaBansal7"
                  className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                />
                <p className="text-[11px] text-slate-400 leading-relaxed">
                  GitHub retired password logins for APIs; use your username for public issue/PR sync, or switch to Personal Access Token for private repositories.
                </p>
              </div>
            ) : (
              <div className="space-y-1.5">
                <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  {connectModalService.service === 'github'
                    ? 'GitHub Personal Access Token'
                    : 'Notion Internal Integration Secret'}
                </label>
                <input
                  type="password"
                  value={accessTokenInput}
                  onChange={(e) => { setAccessTokenInput(e.target.value); setModalError(null); }}
                  placeholder={
                    connectModalService.service === 'github'
                      ? 'ghp_... or github_pat_...'
                      : 'ntn_... or secret_...'
                  }
                  className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                />
                <p className="text-[11px] text-slate-400 leading-relaxed">
                  {connectModalService.service === 'github'
                    ? 'Create a token in GitHub Settings → Developer settings → Personal access tokens (scopes: read:user, repo).'
                    : 'Create an internal integration at notion.so/my-integrations, copy the secret, and share target pages with that integration.'}
                </p>
              </div>
            )}

            {modalError && (
              <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300 flex items-start gap-2">
                <AlertCircle className="w-4 h-4 flex-shrink-0 text-rose-400 mt-0.5" />
                <span>{modalError}</span>
              </div>
            )}

            <div className="p-3 rounded-2xl bg-indigo-950/30 border border-indigo-500/20 text-[11px] text-indigo-300 flex items-start gap-2">
              <ShieldCheck className="w-4 h-4 flex-shrink-0 text-indigo-400 mt-0.5" />
              <span>
                Your token is verified live against the official API before storing and encrypted at rest using Fernet/AES in PostgreSQL.
              </span>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                onClick={() => setConnectModalService(null)}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition"
              >
                Cancel
              </button>
              <button
                onClick={handleExecuteTokenConnect}
                disabled={connectingService !== null}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white shadow-md shadow-indigo-600/30 transition disabled:opacity-50"
              >
                <Check className="w-4 h-4" />
                {connectingService ? 'Verifying...' : 'Verify & Connect'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Google / Microsoft Interactive Connect Modal (App Password + Calendar iCal OR Live OAuth Setup) */}
      {oauthSetupModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-3xl bg-slate-900 border border-slate-800 p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-indigo-600/20 border border-indigo-500/30 text-indigo-400">
                  <Mail className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-white">Connect {oauthSetupModal.name}</h3>
                  <span className="text-[10px] text-indigo-400 font-mono">
                    {oauthSetupModal.service === 'google' ? 'App Password IMAP/SMTP or OAuth2' : 'OAuth2 + PKCE Setup'}
                  </span>
                </div>
              </div>
              <button
                onClick={() => setOauthSetupModal(null)}
                className="text-slate-400 hover:text-slate-200"
              >
                ×
              </button>
            </div>

            {oauthSetupModal.service === 'google' && (
              <div className="flex gap-2 p-1 rounded-xl bg-slate-950 border border-slate-800 text-xs">
                <button
                  onClick={() => setGoogleConnectTab('app_password')}
                  className={`flex-1 py-1.5 rounded-lg font-semibold transition ${
                    googleConnectTab === 'app_password' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  Gmail App Password (Instant)
                </button>
                <button
                  onClick={() => setGoogleConnectTab('oauth')}
                  className={`flex-1 py-1.5 rounded-lg font-semibold transition ${
                    googleConnectTab === 'oauth' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  Google OAuth2 Keys
                </button>
              </div>
            )}

            {oauthSetupModal.service === 'google' && googleConnectTab === 'app_password' ? (
              <div className="space-y-3">
                <p className="text-xs text-slate-300 leading-relaxed">
                  Connect your real Gmail inbox &amp; outbound SMTP right away using a Google App Password (no Google Cloud Console needed). Generate one in{' '}
                  <a
                    href="https://myaccount.google.com/apppasswords"
                    target="_blank"
                    rel="noreferrer"
                    className="text-indigo-400 underline"
                  >
                    myaccount.google.com/apppasswords
                  </a>.
                </p>
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Gmail Address</label>
                  <input
                    type="email"
                    value={gmailEmail}
                    onChange={(e) => setGmailEmail(e.target.value)}
                    placeholder="you@gmail.com"
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">16-Char App Password</label>
                  <input
                    type="password"
                    value={gmailAppPassword}
                    onChange={(e) => setGmailAppPassword(e.target.value)}
                    placeholder="abcd efgh ijkl mnop"
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                    Google Calendar Private iCal URL (Optional)
                  </label>
                  <input
                    type="url"
                    value={googleCalendarIcsUrl}
                    onChange={(e) => { setGoogleCalendarIcsUrl(e.target.value); setModalError(null); }}
                    placeholder="https://calendar.google.com/calendar/ical/.../basic.ics"
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                  />
                </div>
                {modalError && (
                  <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300 flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 flex-shrink-0 text-rose-400 mt-0.5" />
                    <span>{modalError}</span>
                  </div>
                )}
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    onClick={() => setOauthSetupModal(null)}
                    className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleConnectGoogleAppPassword}
                    disabled={connectingService !== null}
                    className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition disabled:opacity-50"
                  >
                    <Check className="w-4 h-4" />
                    {connectingService ? 'Verifying Gmail...' : 'Verify & Connect Gmail'}
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <p className="text-xs text-slate-300 leading-relaxed">
                  Paste your {oauthSetupModal.service === 'google' ? 'Google Cloud' : 'Microsoft Entra'} OAuth Client ID &amp; Secret below—no manual file editing or restart needed. Register this Redirect URI:
                  <code className="block mt-1 text-[11px] text-indigo-300 break-all">{`${window.location.origin}/integrations/callback`}</code>
                </p>
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">OAuth Client ID</label>
                  <input
                    type="text"
                    value={oauthClientId}
                    onChange={(e) => setOauthClientId(e.target.value)}
                    placeholder="your-client-id"
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">OAuth Client Secret</label>
                  <input
                    type="password"
                    value={oauthClientSecret}
                    onChange={(e) => { setOauthClientSecret(e.target.value); setModalError(null); }}
                    placeholder="your-client-secret"
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 placeholder-slate-600 outline-none focus:border-indigo-500 font-mono"
                  />
                </div>
                {modalError && (
                  <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300 flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 flex-shrink-0 text-rose-400 mt-0.5" />
                    <span>{modalError}</span>
                  </div>
                )}
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    onClick={() => setOauthSetupModal(null)}
                    className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleSaveAndLaunchOAuth}
                    disabled={connectingService !== null}
                    className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition disabled:opacity-50"
                  >
                    <Power className="w-4 h-4" />
                    {connectingService ? 'Launching...' : 'Save & Authorize'}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* AI Provider & Free Cloud API Configuration Modal */}
      {aiConfigModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-3xl bg-slate-900 border border-slate-800 p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-indigo-600/20 border border-indigo-500/30 text-indigo-400">
                  <Sparkles className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-white">Configure Sync AI Model Provider</h3>
                  <span className="text-[10px] text-indigo-400 font-mono">Local Ollama or Free Cloud API (Groq / Gemini)</span>
                </div>
              </div>
              <button onClick={() => setAiConfigModal(false)} className="text-slate-400 hover:text-slate-200">×</button>
            </div>

            <div className="grid grid-cols-3 gap-2 text-[11px]">
              <button
                onClick={() => {
                  setAiProviderType('ollama_local');
                  setAiBaseUrl('http://localhost:11434/v1');
                  setAiModel('llama3.2:1b');
                }}
                className="p-2 rounded-xl bg-slate-950 border border-slate-800 hover:border-indigo-500 text-left text-slate-200"
              >
                <div className="font-semibold text-indigo-300">Ollama Local</div>
                <div className="text-[10px] text-slate-400">Free Unlimited</div>
              </button>
              <button
                onClick={() => {
                  setAiProviderType('openai_compatible');
                  setAiBaseUrl('https://api.groq.com/openai/v1');
                  setAiModel('llama-3.3-70b-versatile');
                }}
                className="p-2 rounded-xl bg-slate-950 border border-slate-800 hover:border-indigo-500 text-left text-slate-200"
              >
                <div className="font-semibold text-indigo-300">Groq Cloud</div>
                <div className="text-[10px] text-slate-400">Free API Tier</div>
              </button>
              <button
                onClick={() => {
                  setAiProviderType('openai_compatible');
                  setAiBaseUrl('https://generativelanguage.googleapis.com/v1beta/openai');
                  setAiModel('gemini-2.0-flash');
                }}
                className="p-2 rounded-xl bg-slate-950 border border-slate-800 hover:border-indigo-500 text-left text-slate-200"
              >
                <div className="font-semibold text-indigo-300">Google Gemini</div>
                <div className="text-[10px] text-slate-400">Free AI Studio Key</div>
              </button>
            </div>

            <div className="space-y-2">
              <div>
                <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Endpoint Base URL</label>
                <input
                  type="text"
                  value={aiBaseUrl}
                  onChange={(e) => setAiBaseUrl(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 outline-none focus:border-indigo-500 font-mono"
                />
              </div>
              <div>
                <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Model Name</label>
                <input
                  type="text"
                  value={aiModel}
                  onChange={(e) => setAiModel(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 outline-none focus:border-indigo-500 font-mono"
                />
              </div>
              {aiProviderType === 'openai_compatible' && (
                <div>
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">API Key</label>
                  <input
                    type="password"
                    value={aiApiKey}
                    onChange={(e) => { setAiApiKey(e.target.value); setModalError(null); }}
                    placeholder="gsk_... or AIza..."
                    className="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-100 outline-none focus:border-indigo-500 font-mono"
                  />
                </div>
              )}
            </div>

            {modalError && (
              <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300 flex items-start gap-2">
                <AlertCircle className="w-4 h-4 flex-shrink-0 text-rose-400 mt-0.5" />
                <span>{modalError}</span>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setAiConfigModal(false)}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition"
              >
                Cancel
              </button>
              <button
                onClick={handleConfigureAIProvider}
                disabled={connectingService !== null}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition disabled:opacity-50"
              >
                <Check className="w-4 h-4" />
                {connectingService ? 'Testing...' : 'Verify & Activate AI'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
