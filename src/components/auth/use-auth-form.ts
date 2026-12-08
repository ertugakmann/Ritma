"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth/auth-context";
import { describeAuthFailure, type FormFailure } from "@/lib/auth/forms";

/**
 * Shared submit flow for the login and register forms:
 * send the request, ask the auth provider to confirm the session, and only go to the
 * dashboard once `useAuth()` reports "authenticated".
 */
export function useAuthForm(action: "login" | "register") {
  const auth = useAuth();
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<FormFailure | null>(null);
  const [confirmed, setConfirmed] = useState(false); // request succeeded and refresh finished
  const inFlight = useRef(false); // state updates are async; this blocks a double click

  const authenticated = auth.status === "authenticated";
  useEffect(() => {
    if (authenticated) router.replace("/");
  }, [authenticated, router]);

  async function submit(request: () => Promise<unknown>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setConfirmed(false);
    setFailure(null);
    try {
      await request(); // the session cookie is set by the browser; we never touch it
      await auth.refreshAuth();
      setConfirmed(true);
    } catch (error) {
      setFailure(describeAuthFailure(error, action));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  // The request worked but /auth/me did not confirm a session (cookie blocked, server error).
  const unconfirmed = confirmed && !authenticated;
  const message = unconfirmed
    ? "We could not confirm your session. Please try again."
    : (failure?.message ?? null);

  return {
    submit,
    message,
    fieldErrors: failure?.fields ?? {},
    // Stay disabled while the redirect to the dashboard happens.
    busy: pending || authenticated,
  };
}
