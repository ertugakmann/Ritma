"use client";

import { useRef, useState } from "react";
import { useAuth } from "@/lib/auth/auth-context";
import { describeLogoutFailure } from "@/lib/auth/session-messages";

/**
 * Logout button state. On success the auth state becomes "unauthenticated" and AuthGuard
 * redirects to /login, so this hook does not navigate itself. On failure the user stays
 * signed in and gets a safe message; calling signOut() again retries.
 */
export function useLogout() {
  const { logout } = useAuth();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false); // state updates are async; this blocks a double click

  async function signOut(): Promise<boolean> {
    if (inFlight.current) return false;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      await logout();
      // Stay pending: the protected shell unmounts as the redirect to /login starts.
      return true;
    } catch (failure) {
      setError(describeLogoutFailure(failure));
      inFlight.current = false;
      setPending(false);
      return false;
    }
  }

  return { signOut, pending, error };
}
