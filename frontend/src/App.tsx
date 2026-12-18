import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom';
import confetti from 'canvas-confetti';
import { useQueryClient } from '@tanstack/react-query';

import { api, getAccessToken } from './lib/api';
import { queryKeys } from './lib/queryKeys';
import { AuthProvider, useAuth } from './app/providers/AuthProvider';
import { QueryProvider } from './app/providers/QueryProvider';
import { ThemeProvider, useTheme } from './app/providers/ThemeProvider';
import { AuthScreen } from './app/routes/AuthScreen';
import { SettingsLayout } from './app/routes/SettingsLayout';
import {
  useAgentCatalogQuery,
  useAgentRunsQuery,
  useApprovalsQuery,
  useAutomationsQuery,
  useAutomationTemplatesQuery,
  useDailyPlansQuery,
  useDashboardSummaryQuery,
  useEventsQuery,
  useGoalsQuery,
  useHabitsQuery,
  useInboxMutations,
  useInboxQuery,
  useKnowledgeDocsQuery,
  useMemoriesQuery,
  useNotificationsQuery,
  useOverviewAnalyticsQuery,
  useTaskMutations,
  useTasksQuery,
} from './hooks/queries/useLifeSyncQueries';

import { CommandPalette } from './components/layout/CommandPalette';
import { MobileNavBar } from './components/layout/MobileNavBar';
import { Navbar } from './components/layout/Navbar';
import { NAV_TAB_TO_PATH, Sidebar, type NavTab } from './components/layout/Sidebar';
import { OnboardingWizard } from './components/onboarding/OnboardingWizard';
import { FloatingAIPet } from './components/pet/FloatingAIPet';
import { NotFoundPage } from './components/shared/NotFoundPage';
import { RouteErrorBoundary } from './components/shared/RouteErrorBoundary';
import { QuickCaptureModal } from './components/inbox/QuickCaptureModal';
import { SkeletonBlock } from './components/ui/Primitives';
import type { AICoreStatus } from './types';

// Route-level code-split modules
const PersonalizedDashboard = lazy(() =>
  import('./components/dashboard/PersonalizedDashboard').then((m) => ({ default: m.PersonalizedDashboard }))
);
const InboxView = lazy(() => import('./components/inbox/InboxView').then((m) => ({ default: m.InboxView })));
const FocusView = lazy(() => import('./components/focus/FocusView').then((m) => ({ default: m.FocusView })));
const ProjectDetailView = lazy(() =>
  import('./components/workspace/ProjectDetailView').then((m) => ({ default: m.ProjectDetailView }))
);
const TasksView = lazy(() => import('./components/tasks/TasksView').then((m) => ({ default: m.TasksView })));
const MyWorkspaceView = lazy(() =>
  import('./components/workspace/MyWorkspaceView').then((m) => ({ default: m.MyWorkspaceView }))
);
const PlannerView = lazy(() =>
  import('./components/planner/PlannerView').then((m) => ({ default: m.PlannerView }))
);
const GoalsView = lazy(() => import('./components/goals/GoalsView').then((m) => ({ default: m.GoalsView })));
const HabitsView = lazy(() => import('./components/habits/HabitsView').then((m) => ({ default: m.HabitsView })));
const AIAssistantWorkspace = lazy(() =>
  import('./components/assistant/AIAssistantWorkspace').then((m) => ({ default: m.AIAssistantWorkspace }))
);
const AgentsCatalog = lazy(() =>
  import('./components/agents/AgentsCatalog').then((m) => ({ default: m.AgentsCatalog }))
);
const AutomationsView = lazy(() =>
  import('./components/automations/AutomationsView').then((m) => ({ default: m.AutomationsView }))
);
const MemoryView = lazy(() => import('./components/memory/MemoryView').then((m) => ({ default: m.MemoryView })));
const EmailView = lazy(() => import('./components/email/EmailView').then((m) => ({ default: m.EmailView })));
const NotificationsView = lazy(() =>
  import('./components/notifications/NotificationsView').then((m) => ({ default: m.NotificationsView }))
);
const AnalyticsView = lazy(() =>
  import('./components/analytics/AnalyticsView').then((m) => ({ default: m.AnalyticsView }))
);
const OAuthCallbackView = lazy(() =>
  import('./components/integrations/OAuthCallbackView').then((m) => ({ default: m.OAuthCallbackView }))
);
const IntegrationsView = lazy(() =>
  import('./components/integrations/IntegrationsView').then((m) => ({ default: m.IntegrationsView }))
);
const SettingsView = lazy(() =>
  import('./components/settings/SettingsView').then((m) => ({ default: m.SettingsView }))
);

const RouteLoadingFallback: React.FC = () => (
  <div className="space-y-4 py-4">
    <SkeletonBlock className="h-10 w-64" />
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <SkeletonBlock className="h-32" />
      <SkeletonBlock className="h-32" />
      <SkeletonBlock className="h-32" />
    </div>
  </div>
);

const ProjectRouteSwitch: React.FC<any> = (props) => {
  const { projectId } = useParams();
  if (projectId) {
    return (
      <ProjectDetailView
        projectId={projectId}
        onBack={() => props.onNavigateTab('/projects')}
        onNavigateTab={props.onNavigateTab}
      />
    );
  }
  return <MyWorkspaceView {...props} />;
};

const AuthenticatedShell: React.FC = () => {
  const { user, rolesCatalog, logout, reloadUser } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();

  const primaryRole = user?.roles?.find((r) => r.is_primary)?.role?.slug || 'personal';
  const [activeRole, setActiveRole] = useState<string>(primaryRole);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [quickCaptureOpen, setQuickCaptureOpen] = useState(false);
  const [aiCoreStatus, setAiCoreStatus] = useState<AICoreStatus>('idle');
  const [onboardingBusy, setOnboardingBusy] = useState(false);

  // Assistant Chat State
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [conversations, setConversations] = useState<any[]>([]);
  const [chatHistory, setChatHistory] = useState<any[]>([]);
  const [agentBusy, setAgentBusy] = useState(false);
  const abortControllerRef = useRef<AbortController | null>(null);

  // Independent Feature Queries
  const enabled = Boolean(user?.is_onboarded);
  const dashboardQ = useDashboardSummaryQuery(activeRole, enabled);
  const analyticsQ = useOverviewAnalyticsQuery(enabled);
  const tasksQ = useTasksQuery(activeRole, enabled);
  const goalsQ = useGoalsQuery(activeRole, enabled);
  const habitsQ = useHabitsQuery(activeRole, enabled);
  const eventsQ = useEventsQuery(activeRole, enabled);
  const plansQ = useDailyPlansQuery(enabled);
  const memoriesQ = useMemoriesQuery(enabled);
  const knowledgeQ = useKnowledgeDocsQuery(enabled);
  const automationsQ = useAutomationsQuery(enabled);
  const templatesQ = useAutomationTemplatesQuery(enabled);
  const notificationsQ = useNotificationsQuery(enabled);
  const approvalsQ = useApprovalsQuery(enabled);
  const catalogQ = useAgentCatalogQuery(enabled);
  const runsQ = useAgentRunsQuery(enabled);
  const inboxQ = useInboxQuery('all', enabled);

  const taskMutations = useTaskMutations(activeRole);
  const inboxMutations = useInboxMutations();
  const approvals = approvalsQ.data || [];
  const notifications = notificationsQ.data || [];

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandPaletteOpen((v) => !v);
      }
      if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === 'm') {
        e.preventDefault();
        setQuickCaptureOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, []);

  useEffect(() => {
    if (agentBusy) setAiCoreStatus('processing');
    else if (approvals.length > 0) setAiCoreStatus('awaiting_approval');
    else setAiCoreStatus('idle');
  }, [agentBusy, approvals.length]);

  const navigateTab = (tab: NavTab | string) => {
    const path = NAV_TAB_TO_PATH[tab as NavTab] || (String(tab).startsWith('/') ? String(tab) : `/${tab}`);
    navigate(path);
  };

  const handleCompleteOnboarding = async (onboardingData: any) => {
    setOnboardingBusy(true);
    try {
      await api.post('/users/onboarding', onboardingData);
      try {
        await api.post('/planner/generate', { horizon_days: 1 });
      } catch {
        // planning optional if onboarding goal list was empty
      }
      confetti({ particleCount: 80, spread: 70, origin: { y: 0.6 } });
      await reloadUser();
      navigate('/today');
    } finally {
      setOnboardingBusy(false);
    }
  };

  const loadConversations = async () => {
    try {
      const res = await api.get('/agents/conversations');
      setConversations(res.data || []);
    } catch {
      // ignore initial conversation list errors
    }
  };

  const selectConversation = async (id: string) => {
    setConversationId(id);
    try {
      const res = await api.get(`/agents/conversations/${id}/messages`);
      setChatHistory(
        (res.data || []).map((m: any) => ({
          sender: m.sender,
          content: m.content,
          ...(m.structured_payload || {}),
        }))
      );
      navigate(`/assistant/${id}`);
    } catch {
      setChatHistory([]);
    }
  };

  useEffect(() => {
    if (user?.is_onboarded) {
      loadConversations();
    }
  }, [user?.is_onboarded]);

  const handleStopGeneration = () => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setAgentBusy(false);
    setAiCoreStatus('idle');
  };

  const handleSendMessage = async (msg: string, role?: string) => {
    const text = msg.trim();
    if (!text || agentBusy) return;
    setAgentBusy(true);
    setAiCoreStatus('thinking');
    setChatHistory((prev) => [...prev, { sender: 'user', content: text }]);
    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const token = getAccessToken();
      const response = await fetch('/api/v1/agents/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          message: text,
          conversation_id: conversationId,
          active_role: role || activeRole,
        }),
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        throw new Error(`HTTP ${response.status}`);
      }

      // Stream progressive chunks into the live assistant bubble
      setChatHistory((prev) => [...prev, { sender: 'assistant', content: '' }]);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let finalPayload: any = null;

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split('\n\n');
        buffer = events.pop() || '';
        for (const evt of events) {
          const line = evt.trim();
          if (!line.startsWith('data:')) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          const parsed = JSON.parse(jsonStr);
          if (parsed.type === 'meta' && parsed.conversation_id) {
            setConversationId(parsed.conversation_id);
          } else if (parsed.type === 'delta' && parsed.chunk) {
            setChatHistory((prev) => {
              const next = [...prev];
              const lastIdx = next.length - 1;
              if (lastIdx >= 0 && next[lastIdx].sender === 'assistant') {
                next[lastIdx] = {
                  ...next[lastIdx],
                  content: (next[lastIdx].content || '') + parsed.chunk,
                };
              }
              return next;
            });
          } else if (parsed.type === 'done') {
            finalPayload = parsed.payload;
          }
        }
      }

      if (finalPayload) {
        setConversationId(finalPayload.conversation_id);
        setAiCoreStatus('completed');
        setChatHistory((prev) => {
          const next = [...prev];
          const lastIdx = next.length - 1;
          const richMsg = {
            sender: 'assistant',
            content: finalPayload.reply,
            intent: finalPayload.detected_intent,
            latency_ms: finalPayload.latency_ms,
            steps: finalPayload.steps,
            approvals: finalPayload.pending_approvals,
            clarification_card: finalPayload.clarification_card,
            transaction_plan: finalPayload.transaction_plan,
            spoken_reply: finalPayload.spoken_reply,
            agent_trace: finalPayload.agent_trace,
          };
          if (lastIdx >= 0 && next[lastIdx].sender === 'assistant') next[lastIdx] = richMsg;
          else next.push(richMsg);
          return next;
        });
      }
      await loadConversations();
      await qc.invalidateQueries();
    } catch (err: any) {
      if (err?.name === 'AbortError') {
        setAiCoreStatus('idle');
      } else {
        setAiCoreStatus('error');
        setChatHistory((prev) => [
          ...prev,
          { sender: 'assistant', content: 'Error communicating with LifeSync Orchestrator.', isError: true },
        ]);
      }
    } finally {
      abortControllerRef.current = null;
      setAgentBusy(false);
    }
  };

  const handleRetryLast = () => {
    const lastUser = [...chatHistory].reverse().find((m) => m.sender === 'user');
    if (lastUser?.content) {
      handleSendMessage(lastUser.content, activeRole);
    }
  };

  const handleDecideApproval = async (approvalId: string, decision: 'approved' | 'rejected') => {
    await api.post(`/agents/approvals/${approvalId}/decide`, { decision });
    await qc.invalidateQueries();
  };

  if (user && !user.is_onboarded) {
    return (
      <OnboardingWizard
        user={user}
        rolesCatalog={rolesCatalog}
        onComplete={handleCompleteOnboarding}
        loading={onboardingBusy}
      />
    );
  }

  const availableRoleSlugs = user?.roles?.map((r) => r.role?.slug || r.role_id) || ['personal'];
  const activeNavTab: NavTab =
    (Object.entries(NAV_TAB_TO_PATH).find(([, path]) => location.pathname.startsWith(path))?.[0] as NavTab) ||
    'dashboard';

  return (
    <div className="ls-shell min-h-screen flex bg-[var(--bg)] text-[var(--fg)] transition-colors duration-200">
      <Sidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        user={user}
        activeRole={activeRole}
        pendingApprovalsCount={approvals.length}
        emailUnreadCount={dashboardQ.data?.email_intelligence?.unread_count || 0}
        unreadNotificationsCount={notifications.filter((n) => !n.is_read).length}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <Navbar
          user={user}
          rolesCatalog={rolesCatalog}
          activeRole={activeRole}
          onSelectRole={setActiveRole}
          onOpenCommandPalette={() => setCommandPaletteOpen(true)}
          onOpenQuickCapture={() => setQuickCaptureOpen(true)}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onOpenAssistant={() => navigate('/assistant')}
          onLogout={logout}
          notifications={notifications}
          onMarkNotificationRead={async (id) => {
            await api.patch(`/analytics/notifications/${id}/read`);
            qc.invalidateQueries({ queryKey: queryKeys.notifications.list });
          }}
          theme={theme}
          onToggleTheme={toggleTheme}
        />

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto overflow-x-hidden pb-24 md:pb-12">
          <RouteErrorBoundary>
            <Suspense fallback={<RouteLoadingFallback />}>
              <Routes>
                <Route path="/" element={<Navigate to="/today" replace />} />
                <Route path="/overview" element={<Navigate to="/today" replace />} />
                <Route
                  path="/today"
                  element={
                    <PersonalizedDashboard
                      summary={dashboardQ.data || null}
                      activeRole={activeRole}
                      onSelectRole={setActiveRole}
                      availableRoles={availableRoleSlugs}
                      aiCoreStatus={aiCoreStatus}
                      onNavigateTab={navigateTab}
                      onToggleTask={(taskId, currentStatus) => {
                        const nextStatus = currentStatus === 'completed' ? 'todo' : 'completed';
                        taskMutations.updateTask.mutate({ id: taskId, payload: { status: nextStatus } });
                      }}
                      onLogHabit={async (id, completed = true) => {
                        await api.post(`/habits/${id}/log`, { completed });
                        qc.invalidateQueries({ queryKey: ['habits'] });
                        qc.invalidateQueries({ queryKey: ['dashboard'] });
                      }}
                      onApproveAction={handleDecideApproval}
                      onApproveTransactionPlan={async (planId, decision) => {
                        await api.post(`/executions/plans/${planId}/${decision}`);
                        await qc.invalidateQueries();
                      }}
                      onDeleteEvent={async (eventId) => {
                        await api.delete(`/calendar/events/${eventId}`);
                        qc.invalidateQueries({ queryKey: ['calendar'] });
                        qc.invalidateQueries({ queryKey: ['dashboard'] });
                      }}
                      onQuickCapture={() => setQuickCaptureOpen(true)}
                      onReprioritize={() => {
                        navigate('/assistant');
                        handleSendMessage('Plan my day around my calendar and priority tasks');
                      }}
                    />
                  }
                />
                <Route
                  path="/inbox"
                  element={
                    <InboxView
                      items={inboxQ.data || []}
                      isLoading={inboxQ.isLoading}
                      isError={inboxQ.isError}
                      activeRole={activeRole}
                      onRetryLoad={() => inboxQ.refetch()}
                      onCapture={(payload) => inboxMutations.capture.mutateAsync(payload)}
                      onClassify={(id) => inboxMutations.classify.mutateAsync(id)}
                      onUpdateItem={(id, payload) => inboxMutations.updateItem.mutateAsync({ id, payload })}
                      onConvert={(id, payload) => inboxMutations.convert.mutateAsync({ id, payload })}
                      onDelete={(id) => inboxMutations.remove.mutateAsync(id)}
                      onNavigateTab={navigateTab}
                    />
                  }
                />
                <Route
                  path="/planner"
                  element={
                    <PlannerView
                      events={eventsQ.data || []}
                      dailyPlans={plansQ.data || []}
                      activeRole={activeRole}
                      onCreateEvent={async (payload) => {
                        await api.post('/calendar/events', payload);
                        qc.invalidateQueries({ queryKey: ['calendar'] });
                      }}
                      onDeleteEvent={async (id) => {
                        await api.delete(`/calendar/events/${id}`);
                        qc.invalidateQueries({ queryKey: ['calendar'] });
                      }}
                      onRefreshAll={async () => {
                        await qc.invalidateQueries();
                      }}
                    />
                  }
                />
                <Route path="/calendar" element={<Navigate to="/planner" replace />} />
                <Route
                  path="/tasks/:taskId?"
                  element={
                    <TasksView
                      tasks={tasksQ.data || []}
                      activeRole={activeRole}
                      onCreateTask={async (payload) => {
                        await taskMutations.createTask.mutateAsync(payload);
                      }}
                      onUpdateTask={async (id, payload) => {
                        await taskMutations.updateTask.mutateAsync({ id, payload });
                      }}
                      onDeleteTask={async (id) => {
                        await taskMutations.deleteTask.mutateAsync(id);
                      }}
                      onAIBreakDown={(taskTitle) => {
                        navigate('/assistant');
                        handleSendMessage(`Break down task "${taskTitle}" into concrete subtasks`);
                      }}
                    />
                  }
                />
                <Route
                  path="/projects/:projectId?"
                  element={
                    <ProjectRouteSwitch
                      user={user}
                      rolesCatalog={rolesCatalog}
                      activeRole={activeRole}
                      onSelectRole={setActiveRole}
                      onNavigateTab={navigateTab}
                    />
                  }
                />
                <Route path="/workspace" element={<Navigate to="/projects" replace />} />
                <Route
                  path="/goals/:goalId?"
                  element={
                    <GoalsView
                      goals={goalsQ.data || []}
                      activeRole={activeRole}
                      onCreateGoal={async (payload) => {
                        await api.post('/goals', payload);
                        qc.invalidateQueries({ queryKey: ['goals'] });
                      }}
                      onToggleMilestone={async (_goalId, msId, isCompleted) => {
                        await api.patch(`/milestones/${msId}`, { is_completed: !isCompleted });
                        qc.invalidateQueries({ queryKey: ['goals'] });
                      }}
                      onAIDecomposeGoal={(title) => {
                        navigate('/assistant');
                        handleSendMessage(`Generate concrete steps for strategic goal "${title}"`);
                      }}
                    />
                  }
                />
                <Route
                  path="/habits"
                  element={
                    <HabitsView
                      habits={habitsQ.data || []}
                      activeRole={activeRole}
                      onCreateHabit={async (payload) => {
                        await api.post('/habits', payload);
                        qc.invalidateQueries({ queryKey: ['habits'] });
                      }}
                      onLogHabit={async (id) => {
                        await api.post(`/habits/${id}/log`, { completed: true });
                        qc.invalidateQueries({ queryKey: ['habits'] });
                        qc.invalidateQueries({ queryKey: ['dashboard'] });
                      }}
                    />
                  }
                />
                <Route
                  path="/focus"
                  element={
                    <FocusView
                      tasks={tasksQ.data || []}
                      onRefreshAll={async () => {
                        await qc.invalidateQueries();
                      }}
                    />
                  }
                />
                <Route
                  path="/insights"
                  element={<AnalyticsView overview={analyticsQ.data} activeRole={activeRole} />}
                />
                <Route path="/analytics" element={<Navigate to="/insights" replace />} />
                <Route
                  path="/assistant/:conversationId?"
                  element={
                    <AIAssistantWorkspace
                      chatHistory={chatHistory}
                      agentBusy={agentBusy}
                      onSendMessage={handleSendMessage}
                      onStopGeneration={handleStopGeneration}
                      onRetryLast={handleRetryLast}
                      pendingApprovals={approvals}
                      onDecideApproval={handleDecideApproval}
                      activeRole={activeRole}
                      onSelectRole={setActiveRole}
                      availableRoles={availableRoleSlugs}
                      conversations={conversations}
                      activeConversationId={conversationId}
                      onSelectConversation={selectConversation}
                      onNewConversation={() => {
                        setConversationId(null);
                        setChatHistory([]);
                        navigate('/assistant');
                      }}
                      onRenameConversation={async (id, title) => {
                        await api.patch(`/agents/conversations/${id}`, { title });
                        await loadConversations();
                      }}
                      onArchiveConversation={async (id) => {
                        await api.patch(`/agents/conversations/${id}`, { is_archived: true });
                        if (conversationId === id) {
                          setConversationId(null);
                          setChatHistory([]);
                        }
                        await loadConversations();
                      }}
                      onDeleteConversation={async (id) => {
                        await api.delete(`/agents/conversations/${id}`);
                        if (conversationId === id) {
                          setConversationId(null);
                          setChatHistory([]);
                        }
                        await loadConversations();
                      }}
                    />
                  }
                />
                <Route
                  path="/knowledge/:collectionId?"
                  element={
                    <MemoryView
                      memories={memoriesQ.data || []}
                      knowledgeDocs={knowledgeQ.data || []}
                      activeRole={activeRole}
                      memoryEnabled={user?.preferences?.memory_enabled ?? true}
                      onToggleMemoryEnabled={async (next) => {
                        await api.post('/memory/settings', { memory_enabled: next });
                        await reloadUser();
                      }}
                      onAddMemory={async (payload) => {
                        await api.post('/memory', payload);
                        qc.invalidateQueries({ queryKey: queryKeys.memory.list });
                      }}
                      onUpdateMemory={async (id, payload) => {
                        await api.patch(`/memory/${id}`, payload);
                        qc.invalidateQueries({ queryKey: queryKeys.memory.list });
                      }}
                      onDeleteMemory={async (id) => {
                        await api.delete(`/memory/${id}`);
                        qc.invalidateQueries({ queryKey: queryKeys.memory.list });
                      }}
                      onIngestKnowledge={async (payload) => {
                        await api.post('/knowledge/ingest', payload);
                        qc.invalidateQueries({ queryKey: queryKeys.memory.knowledge });
                      }}
                      onDeleteKnowledge={async (id) => {
                        await api.delete(`/knowledge/${id}`);
                        qc.invalidateQueries({ queryKey: queryKeys.memory.knowledge });
                      }}
                      onSearchKnowledge={async (query) => {
                        const res = await api.get(`/knowledge/search?q=${encodeURIComponent(query)}`);
                        return res.data;
                      }}
                      onSearchMemories={async (query) => {
                        const res = await api.get(`/memory/search?q=${encodeURIComponent(query)}`);
                        return res.data;
                      }}
                    />
                  }
                />
                <Route path="/memory" element={<Navigate to="/knowledge" replace />} />
                <Route
                  path="/automations/:automationId?"
                  element={
                    <AutomationsView
                      rules={automationsQ.data || []}
                      templates={templatesQ.data || []}
                      onCreateRule={async (payload) => {
                        await api.post('/automations', payload);
                        qc.invalidateQueries({ queryKey: queryKeys.automations.list });
                      }}
                      onToggleRule={async (id, isActive) => {
                        await api.patch(`/automations/${id}`, { is_active: isActive });
                        qc.invalidateQueries({ queryKey: queryKeys.automations.list });
                      }}
                      onTriggerRule={async (id) => {
                        const res = await api.post(`/automations/${id}/trigger`);
                        await qc.invalidateQueries({ queryKey: queryKeys.notifications.list });
                        return res.data;
                      }}
                      onDeleteRule={async (id) => {
                        await api.delete(`/automations/${id}`);
                        qc.invalidateQueries({ queryKey: queryKeys.automations.list });
                      }}
                    />
                  }
                />
                <Route
                  path="/email"
                  element={
                    <EmailView
                      onNavigateTab={navigateTab}
                      onRefreshData={async () => {
                        await qc.invalidateQueries();
                      }}
                    />
                  }
                />
                <Route
                  path="/notifications"
                  element={
                    <NotificationsView
                      notifications={notifications}
                      onMarkRead={async (id) => {
                        await api.patch(`/analytics/notifications/${id}/read`);
                        qc.invalidateQueries({ queryKey: queryKeys.notifications.list });
                      }}
                      onMarkAllRead={async () => {
                        const unread = notifications.filter((n) => !n.is_read);
                        await Promise.all(unread.map((n) => api.patch(`/analytics/notifications/${n.id}/read`)));
                        qc.invalidateQueries({ queryKey: queryKeys.notifications.list });
                      }}
                      onNavigateTab={navigateTab}
                    />
                  }
                />

                <Route path="/settings" element={<SettingsLayout />}>
                  <Route index element={<Navigate to="/settings/profile" replace />} />
                  {['profile', 'preferences', 'security', 'privacy'].map((sub) => (
                    <Route
                      key={sub}
                      path={sub}
                      element={
                        <SettingsView
                          user={user}
                          rolesCatalog={rolesCatalog}
                          onUpdateProfile={async (profilePayload) => {
                            await api.patch('/users/profile', profilePayload);
                            await reloadUser();
                          }}
                          onUpdatePreferences={async (prefPayload) => {
                            await api.patch('/users/preferences', prefPayload);
                            await reloadUser();
                            await qc.invalidateQueries();
                          }}
                          theme={theme}
                          onToggleTheme={toggleTheme}
                        />
                      }
                    />
                  ))}
                  <Route path="integrations" element={<IntegrationsView />} />
                  <Route
                    path="ai"
                    element={
                      <AgentsCatalog
                        catalog={catalogQ.data || []}
                        runs={runsQ.data || []}
                        activeRole={activeRole}
                        onRunTestPrompt={(prompt) => {
                          navigate('/assistant');
                          handleSendMessage(prompt);
                        }}
                      />
                    }
                  />
                </Route>
                <Route path="/integrations/callback" element={<OAuthCallbackView />} />
                <Route path="/integrations" element={<Navigate to="/settings/integrations" replace />} />
                <Route path="/agents" element={<Navigate to="/settings/ai" replace />} />
                <Route path="*" element={<NotFoundPage />} />
              </Routes>
            </Suspense>
          </RouteErrorBoundary>
        </main>
      </div>

      <CommandPalette
        isOpen={commandPaletteOpen}
        onClose={() => setCommandPaletteOpen(false)}
        onSelectTab={navigateTab}
        onSelectRole={setActiveRole}
        onOpenQuickCapture={() => setQuickCaptureOpen(true)}
        availableRoles={availableRoleSlugs}
      />

      <QuickCaptureModal
        isOpen={quickCaptureOpen}
        onClose={() => setQuickCaptureOpen(false)}
        onOpenInbox={() => navigate('/inbox')}
        onCapture={async (rawContent) => {
          await inboxMutations.capture.mutateAsync({
            raw_content: rawContent,
            source: 'quick_capture',
            auto_classify: true,
          });
        }}
      />

      <MobileNavBar onOpenMenu={() => setMobileMenuOpen(true)} />

      <FloatingAIPet
        user={user}
        activeRole={activeRole}
        activeTab={activeNavTab}
        onTabChange={navigateTab}
        onRefreshData={async () => {
          await qc.invalidateQueries();
        }}
        approvals={approvals}
        onDecideApproval={handleDecideApproval}
        aiCoreStatus={aiCoreStatus}
        onStatusChange={setAiCoreStatus}
        summary={dashboardQ.data}
      />
    </div>
  );
};

export const AppContent: React.FC = () => {
  const { isAuthenticated, isBootstrapping } = useAuth();
  if (isBootstrapping) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg)] text-[var(--fg-muted)] text-xs">
        Restoring secure session...
      </div>
    );
  }
  if (!isAuthenticated) {
    return <AuthScreen />;
  }
  return <AuthenticatedShell />;
};

export default function App() {
  return (
    <QueryProvider>
      <ThemeProvider>
        <AuthProvider>
          <BrowserRouter>
            <AppContent />
          </BrowserRouter>
        </AuthProvider>
      </ThemeProvider>
    </QueryProvider>
  );
}
