"use client";

// Plain createElement instead of JSX so the node test runner (no TSX support) can load this.
import { createContext, createElement, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type { ReactNode } from "react";
import type { AuthState, User } from "../../types/auth.ts";
import { apiRequest } from "../api/client.ts";
import { createAuthStore } from "./auth-store.ts";

export type AuthContextValue = AuthState & {
  /** Re-checks /auth/me. Call it after login or registration succeeds. Never rejects. */
  refreshAuth: () => Promise<void>;
};

export const AuthContext = createContext<AuthContextValue | null>(null);

/** The single place /auth/me is called. The session cookie is sent by the API client. */
export function fetchCurrentUser(signal: AbortSignal): Promise<User> {
  return apiRequest<User>("/auth/me", { signal });
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [store] = useState(() => createAuthStore(fetchCurrentUser));
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot);

  // Strict Mode runs this mount -> unmount -> mount: stop() cancels the first request and
  // start() issues the second, so only one result is ever applied.
  useEffect(() => {
    store.start();
    return () => store.stop();
  }, [store]);

  const value = useMemo<AuthContextValue>(
    () => ({ ...state, refreshAuth: async () => void (await store.refresh()) }),
    [state, store],
  );
  return createElement(AuthContext.Provider, { value }, children);
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) throw new Error("useAuth must be used inside <AuthProvider>.");
  return value;
}
