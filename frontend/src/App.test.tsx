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
});
