import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { queryKeys } from '../../lib/queryKeys';
import type {
  ActionApproval,
  AgentRun,
  AutomationRule,
  CalendarEvent,
  DailyPlan,
  DashboardSummary,
  Goal,
  Habit,
  InboxItem,
  KnowledgeDocument,
  Memory,
  Notification,
  Project,
  Task,
} from '../../types';

const roleParam = (role: string) => (role !== 'all' ? { role_context: role } : {});

export function useDashboardSummaryQuery(activeRole: string, enabled = true) {
  return useQuery<DashboardSummary>({
    queryKey: queryKeys.dashboard.summary(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/dashboard/summary', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useOverviewAnalyticsQuery(enabled = true) {
  return useQuery<any>({
    queryKey: queryKeys.dashboard.analyticsOverview,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/analytics/overview', { signal });
      return data;
    },
    enabled,
  });
}

export function useTasksQuery(activeRole: string, enabled = true) {
  return useQuery<Task[]>({
    queryKey: queryKeys.tasks.list(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/tasks', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useProjectsQuery(activeRole: string, enabled = true) {
  return useQuery<Project[]>({
    queryKey: queryKeys.projects.list(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/projects', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useGoalsQuery(activeRole: string, enabled = true) {
  return useQuery<Goal[]>({
    queryKey: queryKeys.goals.list(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/goals', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useHabitsQuery(activeRole: string, enabled = true) {
  return useQuery<Habit[]>({
    queryKey: queryKeys.habits.list(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/habits', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useEventsQuery(activeRole: string, enabled = true) {
  return useQuery<CalendarEvent[]>({
    queryKey: queryKeys.calendar.events(activeRole),
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/calendar/events', { params: roleParam(activeRole), signal });
      return data;
    },
    enabled,
  });
}

export function useDailyPlansQuery(enabled = true) {
  return useQuery<DailyPlan[]>({
    queryKey: queryKeys.calendar.dailyPlans,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/calendar/daily-plans', { signal });
      return data;
    },
    enabled,
  });
}

export function useMemoriesQuery(enabled = true) {
  return useQuery<Memory[]>({
    queryKey: queryKeys.memory.list,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/memory', { signal });
      return data;
    },
    enabled,
  });
}

export function useKnowledgeDocsQuery(enabled = true) {
  return useQuery<KnowledgeDocument[]>({
    queryKey: queryKeys.memory.knowledge,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/knowledge', { signal });
      return data;
    },
    enabled,
  });
}

export function useAutomationsQuery(enabled = true) {
  return useQuery<AutomationRule[]>({
    queryKey: queryKeys.automations.list,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/automations', { signal });
      return data;
    },
    enabled,
  });
}

export function useAutomationTemplatesQuery(enabled = true) {
  return useQuery<any[]>({
    queryKey: queryKeys.automations.templates,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/automations/templates', { signal });
      return data;
    },
    enabled,
  });
}

export function useNotificationsQuery(enabled = true) {
  return useQuery<Notification[]>({
    queryKey: queryKeys.notifications.list,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/analytics/notifications', { signal });
      return data;
    },
    enabled,
  });
}

export function useApprovalsQuery(enabled = true) {
  return useQuery<ActionApproval[]>({
    queryKey: queryKeys.agents.approvals,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/agents/approvals?status_filter=pending', { signal });
      return data;
    },
    enabled,
  });
}

export function useAgentCatalogQuery(enabled = true) {
  return useQuery<any[]>({
    queryKey: queryKeys.agents.catalog,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/agents/catalog', { signal });
      return data;
    },
    enabled,
  });
}

export function useAgentRunsQuery(enabled = true) {
  return useQuery<AgentRun[]>({
    queryKey: queryKeys.agents.runs,
    queryFn: async ({ signal }) => {
      const { data } = await api.get('/agents/runs?limit=15', { signal });
      return data;
    },
    enabled,
  });
}

export function useTaskMutations(activeRole: string) {
  const qc = useQueryClient();

  const invalidateTasksAndSummary = () => {
    qc.invalidateQueries({ queryKey: ['tasks'] });
    qc.invalidateQueries({ queryKey: ['dashboard'] });
    qc.invalidateQueries({ queryKey: queryKeys.dashboard.analyticsOverview });
  };

  const createTask = useMutation({
    mutationFn: (payload: any) => api.post('/tasks', payload).then((r) => r.data),
    onSuccess: invalidateTasksAndSummary,
  });

  const updateTask = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: any }) =>
      api.patch(`/tasks/${id}`, payload).then((r) => r.data),
    onMutate: async ({ id, payload }) => {
      await qc.cancelQueries({ queryKey: queryKeys.tasks.list(activeRole) });
      const prev = qc.getQueryData<Task[]>(queryKeys.tasks.list(activeRole));
      if (prev) {
        qc.setQueryData<Task[]>(
          queryKeys.tasks.list(activeRole),
          prev.map((t) => (t.id === id ? { ...t, ...payload } : t))
        );
      }
      return { prev };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.prev) qc.setQueryData(queryKeys.tasks.list(activeRole), ctx.prev);
    },
    onSettled: invalidateTasksAndSummary,
  });

  const deleteTask = useMutation({
    mutationFn: (id: string) => api.delete(`/tasks/${id}`),
    onSuccess: invalidateTasksAndSummary,
  });

  return { createTask, updateTask, deleteTask };
}

export function useInboxQuery(statusFilter = 'all', enabled = true) {
  return useQuery<InboxItem[]>({
    queryKey: queryKeys.inbox.list(statusFilter),
    queryFn: async ({ signal }) => {
      const params = statusFilter && statusFilter !== 'all' ? { status: statusFilter } : {};
      const { data } = await api.get('/inbox', { params, signal });
      return data;
    },
    enabled,
  });
}

export function useInboxMutations() {
  const qc = useQueryClient();

  const invalidateInboxAndDomains = () => {
    qc.invalidateQueries({ queryKey: ['inbox'] });
    qc.invalidateQueries({ queryKey: ['tasks'] });
    qc.invalidateQueries({ queryKey: ['goals'] });
    qc.invalidateQueries({ queryKey: ['projects'] });
    qc.invalidateQueries({ queryKey: ['habits'] });
    qc.invalidateQueries({ queryKey: ['calendar'] });
    qc.invalidateQueries({ queryKey: ['dashboard'] });
  };

  const capture = useMutation({
    mutationFn: (payload: { raw_content: string; source?: string; auto_classify?: boolean }) =>
      api.post('/inbox', payload).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inbox'] }),
  });

  const classify = useMutation({
    mutationFn: (id: string) => api.post(`/inbox/${id}/classify`).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inbox'] }),
  });

  const updateItem = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: any }) =>
      api.patch(`/inbox/${id}`, payload).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inbox'] }),
  });

  const convert = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: any }) =>
      api.post(`/inbox/${id}/convert`, payload).then((r) => r.data),
    onSuccess: invalidateInboxAndDomains,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/inbox/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inbox'] }),
  });

  return { capture, classify, updateItem, convert, remove };
}
