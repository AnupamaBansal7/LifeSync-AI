export const queryKeys = {
  auth: {
    me: ['auth', 'me'] as const,
    rolesCatalog: ['users', 'roles-catalog'] as const,
    sessions: ['auth', 'sessions'] as const,
  },
  dashboard: {
    summary: (role: string) => ['dashboard', 'summary', role] as const,
    analyticsOverview: ['analytics', 'overview'] as const,
  },
  inbox: {
    list: (status?: string) => ['inbox', 'list', status || 'all'] as const,
  },
  tasks: {
    list: (role: string) => ['tasks', 'list', role] as const,
    detail: (id: string) => ['tasks', 'detail', id] as const,
  },
  projects: {
    list: (role: string) => ['projects', 'list', role] as const,
    detail: (id: string) => ['projects', 'detail', id] as const,
  },
  goals: {
    list: (role: string) => ['goals', 'list', role] as const,
    detail: (id: string) => ['goals', 'detail', id] as const,
  },
  habits: {
    list: (role: string) => ['habits', 'list', role] as const,
  },
  calendar: {
    events: (role: string) => ['calendar', 'events', role] as const,
    dailyPlans: ['calendar', 'daily-plans'] as const,
  },
  focus: {
    sessions: ['focus', 'sessions'] as const,
  },
  memory: {
    list: ['memory', 'list'] as const,
    knowledge: ['knowledge', 'list'] as const,
  },
  automations: {
    list: ['automations', 'list'] as const,
    templates: ['automations', 'templates'] as const,
    logs: ['automations', 'logs'] as const,
  },
  notifications: {
    list: ['notifications', 'list'] as const,
  },
  agents: {
    approvals: ['agents', 'approvals'] as const,
    catalog: ['agents', 'catalog'] as const,
    runs: ['agents', 'runs'] as const,
    conversations: ['agents', 'conversations'] as const,
  },
  reviews: {
    list: ['reviews', 'list'] as const,
  },
};
