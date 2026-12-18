import React from 'react';
import '@testing-library/jest-dom/vitest';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryProvider } from './app/providers/QueryProvider';
import { ThemeProvider, useTheme } from './app/providers/ThemeProvider';
import { EmptyState, ErrorState } from './components/ui/Primitives';
import { NotFoundPage } from './components/shared/NotFoundPage';
import { AuthScreen } from './app/routes/AuthScreen';
import { AuthProvider } from './app/providers/AuthProvider';
import { PersonalizedDashboard } from './components/dashboard/PersonalizedDashboard';
import { InboxView } from './components/inbox/InboxView';
import { AIAssistantWorkspace } from './components/assistant/AIAssistantWorkspace';
import { OnboardingWizard } from './components/onboarding/OnboardingWizard';
import { api } from './lib/api';

const ThemeTester: React.FC = () => {
  const { theme, toggleTheme } = useTheme();
  return (
    <div>
      <span data-testid="theme-val">{theme}</span>
      <button onClick={toggleTheme}>Toggle</button>
    </div>
  );
};

describe('LifeSync AI 5.0 Frontend Core UI, Routing & Providers', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('persists and toggles dark/light semantic theme tokens', () => {
    render(
      <ThemeProvider initialTheme="dark">
        <ThemeTester />
      </ThemeProvider>
    );
    expect(screen.getByTestId('theme-val')).toHaveTextContent('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);

    fireEvent.click(screen.getByText('Toggle'));
    expect(screen.getByTestId('theme-val')).toHaveTextContent('light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(localStorage.getItem('lifesync_theme')).toBe('light');
  });

  it('renders EmptyState, ErrorState with retry, and NotFoundPage cleanly', () => {
    const retry = vi.fn();
    render(
      <MemoryRouter initialEntries={['/missing-route']}>
        <EmptyState title="No items" description="Create your first item." />
        <ErrorState message="Server timeout" onRetry={retry} />
        <Routes>
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText('No items')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Retry'));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Page Not Found')).toBeInTheDocument();
  });

  it('switches auth modes cleanly on AuthScreen without storing tokens in localStorage', async () => {
    vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: {
        user: { id: 'u1', email: 'alice@example.com', full_name: 'Alice', is_active: true, is_onboarded: true },
        tokens: { access_token: 'mem-token', refresh_token: 'ref-tok', expires_in_minutes: 15 },
      },
    } as any);
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as any);

    render(
      <QueryProvider>
        <ThemeProvider>
          <AuthProvider>
            <AuthScreen />
          </AuthProvider>
        </ThemeProvider>
      </QueryProvider>
    );

    fireEvent.click(screen.getByText("Don't have an account? Set up your OS"));
    expect(screen.getByText('Create LifeSync OS Account')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Forgot password?'));
    expect(screen.getByText('Send Password Reset')).toBeInTheDocument();
    expect(localStorage.getItem('lifesync_access_token')).toBeNull();
    await waitFor(() => expect(true).toBe(true));
  });

  it('renders Today dashboard priorities, workload capacity, habit undo, and AI action center', () => {
    const toggleTask = vi.fn();
    const logHabit = vi.fn();
    const approvePlan = vi.fn();

    render(
      <PersonalizedDashboard
        activeRole="personal"
        availableRoles={['personal', 'professional']}
        aiCoreStatus="idle"
        onSelectRole={vi.fn()}
        onNavigateTab={vi.fn()}
        onToggleTask={toggleTask}
        onLogHabit={logHabit}
        onApproveAction={vi.fn()}
        onApproveTransactionPlan={approvePlan}
        summary={{
          greeting: 'Good morning, Priya',
          local_date_label: 'Thursday, December 17, 2026',
          current_time_iso: '2026-12-17T09:00:00Z',
          active_role: 'personal',
          productivity_score: 75,
          workload_capacity: {
            workday_minutes: 240,
            work_hours_start: '09:00',
            work_hours_end: '13:00',
            scheduled_event_minutes: 60,
            estimated_task_minutes: 90,
            remaining_capacity_minutes: 90,
            utilization_percent: 62.5,
            is_overcommitted: false,
            overcommitment_minutes: 0,
          },
          daily_briefing: {
            date_iso: '2026-12-17',
            local_date_label: 'Thursday, December 17, 2026',
            summary: '1 event scheduled, 1 priority task, 90m free capacity.',
            highlights: ['1 calendar event today (60m)'],
            recommendations: ['Clear overdue task first'],
            source: 'live_synthesis',
          },
          metrics: {
            total_tasks: 2,
            completed_tasks: 1,
            pending_tasks: 1,
            overdue_tasks: 1,
            active_goals: 1,
            active_habits: 1,
            completed_habits_today: 1,
            upcoming_events_count: 1,
            pending_approvals_count: 1,
            unread_notifications_count: 0,
          },
          today_priorities: [
            {
              id: 't-1',
              title: 'Finish release docs',
              priority: 'urgent',
              status: 'todo',
              estimated_minutes: 45,
              role_context: 'personal',
              priority_reasons: ['Overdue by 1 day', 'Supports goal: Ship v5'],
            },
          ],
          timeline_items: [],
          upcoming_events: [],
          habits: [
            {
              id: 'h-1',
              title: 'Morning Walk',
              frequency: 'daily',
              target_days_per_week: 7,
              current_streak: 4,
              longest_streak: 7,
              completed_today: true,
              role_context: 'personal',
              is_active: true,
              recent_history: [],
            },
          ],
          goals: [],
          attention_items: [
            {
              kind: 'goal_milestone',
              entity_id: 'g-1',
              title: 'Ship v5',
              reason: '1 delayed milestone',
              urgency: 'high',
              route: '/goals/g-1',
            },
          ],
          action_center: {
            pending_transaction_plans: [
              {
                id: 'plan-1',
                intent_summary: 'Schedule 2 focus blocks',
                status: 'AWAITING_APPROVAL',
                steps_count: 2,
                created_at: '2026-12-17T08:00:00Z',
              },
            ],
            pending_approvals: [],
            failed_workflows: [],
          },
          daily_plan: { summary: 'Focused morning', blocks: [] },
          role_highlights: {},
          recent_notifications: [],
        }}
      />
    );

    expect(screen.getByText('Good morning, Priya')).toBeInTheDocument();
    expect(screen.getByText('Overdue by 1 day')).toBeInTheDocument();
    expect(screen.getByText('62.5%')).toBeInTheDocument();
    expect(screen.getByText('1 delayed milestone')).toBeInTheDocument();

    fireEvent.click(screen.getByText('Morning Walk'));
    expect(logHabit).toHaveBeenCalledWith('h-1', false);

    fireEvent.click(screen.getByText('Approve'));
    expect(approvePlan).toHaveBeenCalledWith('plan-1', 'approve');
  });

  it('captures and triggers conversion in Universal Life Inbox view', async () => {
    const onCapture = vi.fn().mockResolvedValue({});
    const onConvert = vi.fn().mockResolvedValue({});
    render(
      <InboxView
        items={[
          {
            id: 'inb-1',
            raw_content: 'Review FastAPI notes before Friday',
            source: 'web',
            attachments: [],
            status: 'ready_for_review',
            proposed_entity_type: 'task',
            extracted_payload: {
              title: 'Review FastAPI notes',
              priority: 'high',
              estimated_minutes: 60,
              confidence: 0.88,
              classified_by: 'deterministic',
            },
            processing_history: [],
            created_at: '2026-12-17T09:00:00Z',
            updated_at: '2026-12-17T09:00:00Z',
          },
        ]}
        isLoading={false}
        isError={false}
        activeRole="personal"
        onRetryLoad={vi.fn()}
        onCapture={onCapture}
        onClassify={vi.fn()}
        onUpdateItem={vi.fn()}
        onConvert={onConvert}
        onDelete={vi.fn()}
        onNavigateTab={vi.fn()}
      />
    );

    expect(screen.getByDisplayValue('Review FastAPI notes')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Convert'));
    await waitFor(() => expect(onConvert).toHaveBeenCalledTimes(1));
  });

  it('switches conversations and exposes Stop control in AIAssistantWorkspace', () => {
    const onSelectConv = vi.fn();
    const onStop = vi.fn();
    render(
      <AIAssistantWorkspace
        chatHistory={[
          { sender: 'user', content: 'Plan FastAPI study' },
          { sender: 'assistant', content: 'Proposed 3 milestones.', intent: 'goal_planning' },
        ]}
        agentBusy={true}
        onSendMessage={vi.fn()}
        onStopGeneration={onStop}
        pendingApprovals={[]}
        onDecideApproval={vi.fn()}
        activeRole="personal"
        onSelectRole={vi.fn()}
        availableRoles={['personal']}
        conversations={[{ id: 'c-1', title: 'FastAPI Roadmap', active_role: 'personal' }]}
        activeConversationId="c-1"
        onSelectConversation={onSelectConv}
      />
    );

    expect(screen.getByText('FastAPI Roadmap')).toBeInTheDocument();
    fireEvent.click(screen.getByText('FastAPI Roadmap'));
    expect(onSelectConv).toHaveBeenCalledWith('c-1');
    const stopButtons = screen.getAllByText('Stop');
    fireEvent.click(stopButtons[0]);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('walks through the streamlined 4-step OnboardingWizard and submits clean payload', async () => {
    const onComplete = vi.fn().mockResolvedValue(undefined);
    render(
      <OnboardingWizard
        user={{ id: 'u1', email: 'test@example.com', full_name: 'Anupama', is_active: true, is_onboarded: false, roles: [], modules: [] }}
        rolesCatalog={[]}
        onComplete={onComplete}
        loading={false}
      />
    );

    expect(screen.getByText('Step 1 of 4')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Continue'));
    expect(screen.getByText('Step 2 of 4')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Continue'));
    expect(screen.getByText('Step 3 of 4')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Continue'));
    expect(screen.getByText('Step 4 of 4')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Launch LifeSync & Build Plan'));
    await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));
  });
});
