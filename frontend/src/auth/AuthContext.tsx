import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, configureAuth } from "../api/client";
import type { UserOut } from "../api/types";

/** The JWT lives in memory and sessionStorage (cleared when the tab closes).
 *  It is short-lived (60 min by default) and roles are enforced server-side. */
const STORAGE_KEY = "geoheat.token";

function readToken(): string | null {
  try {
    return sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

interface AuthState {
  user: UserOut | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<void>;
  /** Create a viewer account, then log in with it. */
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(readToken);
  const queryClient = useQueryClient();

  const logout = useCallback(() => {
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      /* storage unavailable */
    }
    setToken(null);
    queryClient.removeQueries({ queryKey: ["me"] });
  }, [queryClient]);

  // Must run before the "me" query below fires so its request carries the token.
  configureAuth(() => token, logout);
  useEffect(() => configureAuth(() => token, logout), [token, logout]);

  const me = useQuery({
    queryKey: ["me", token],
    queryFn: () => api.get<UserOut>("/api/auth/me"),
    enabled: token !== null,
    retry: false,
    staleTime: 5 * 60_000,
  });

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.postForm<{ access_token: string }>("/api/auth/login", { username: email, password });
    try {
      sessionStorage.setItem(STORAGE_KEY, res.access_token);
    } catch {
      /* keep in memory only */
    }
    setToken(res.access_token);
  }, []);

  const register = useCallback(async (name: string, email: string, password: string) => {
    await api.post<UserOut>("/api/auth/register", { name, email, password });
    await login(email, password);
  }, [login]);

  const value = useMemo<AuthState>(
    () => ({ user: me.data ?? null, isLoading: token !== null && me.isLoading, login, register, logout }),
    [me.data, me.isLoading, token, login, register, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// The hook belongs with its provider; fast refresh then reloads this file fully, which is fine.
// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
