import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  api,
  clearAccessToken,
  refreshAccessTokenSingleFlight,
  registerSessionExpiredHandler,
  setAccessToken,
} from '../../lib/api';
import { queryClient } from './QueryProvider';
import { queryKeys } from '../../lib/queryKeys';
import type { Role, User } from '../../types';

interface AuthContextValue {
  user: User | null;
  rolesCatalog: Role[];
  isAuthenticated: boolean;
  isBootstrapping: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (fullName: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  reloadUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [rolesCatalog, setRolesCatalog] = useState<Role[]>([]);
  const [isBootstrapping, setIsBootstrapping] = useState(true);

  const clearSessionState = useCallback(() => {
    clearAccessToken();
    setUser(null);
    queryClient.clear();
  }, []);

  const loadUserAndRoles = useCallback(async () => {
    const [meRes, catRes] = await Promise.all([
      api.get('/auth/me'),
      api.get('/users/roles/catalog'),
    ]);
    setUser(meRes.data);
    setRolesCatalog(catRes.data || []);
    queryClient.setQueryData(queryKeys.auth.me, meRes.data);
    queryClient.setQueryData(queryKeys.auth.rolesCatalog, catRes.data || []);
  }, []);

  useEffect(() => {
    registerSessionExpiredHandler(clearSessionState);
    let active = true;
    (async () => {
      try {
        const refreshed = await refreshAccessTokenSingleFlight();
        if (active && refreshed) {
          await loadUserAndRoles();
        }
      } catch {
        if (active) clearSessionState();
      } finally {
        if (active) setIsBootstrapping(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [clearSessionState, loadUserAndRoles]);

  const login = async (email: string, password: string) => {
    const res = await api.post('/auth/login', { email, password });
    setAccessToken(res.data.tokens.access_token);
    await loadUserAndRoles();
  };

  const register = async (fullName: string, email: string, password: string) => {
    const res = await api.post('/auth/register', { full_name: fullName, email, password });
    setAccessToken(res.data.tokens.access_token);
    await loadUserAndRoles();
  };

  const logout = async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      // Proceed cleanly even if cookie already expired
    }
    clearSessionState();
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        rolesCatalog,
        isAuthenticated: Boolean(user),
        isBootstrapping,
        login,
        register,
        logout,
        reloadUser: loadUserAndRoles,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
