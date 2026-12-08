"use client";

import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { CloudOff, Loader2 } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Logo } from "@/components/layout/logo";
import { useAuth } from "@/lib/auth/auth-context";
import { guardView } from "@/lib/auth/guard";
import { describeSessionError } from "@/lib/auth/session-messages";
import type { AuthErrorReason } from "@/types/auth";
import { SubmitButton } from "./auth-parts";

/**
 * Renders its children only once /auth/me has confirmed a session.
 *
 *   loading          -> "Checking your session…", nothing protected is rendered
 *   unauthenticated  -> redirect to /login (only a 401 or a confirmed logout gets here)
 *   error            -> recoverable error screen with a retry, never a redirect
 *   authenticated    -> children
 *
 * This only decides what the browser shows. The API authorizes every request on its own;
 * Next.js cannot see the session cookie (it is host-only for the API), so there is no
 * server-side or proxy check to add here.
 */
export function AuthGuard({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const router = useRouter();
  const view = guardView(auth.status);

  useEffect(() => {
    if (view === "redirect") router.replace("/login");
  }, [view, router]);

  if (view === "content") return children;
  if (auth.status === "error") {
    return <SessionError reason={auth.reason} refreshAuth={auth.refreshAuth} />;
  }
  return <SessionPending label={view === "redirect" ? "Redirecting to sign in…" : "Checking your session…"} />;
}

/** Same frame as the login and register pages: centred, logo on top, no app navigation. */
function GateFrame({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center gap-8 px-4 py-10 sm:px-6">
      <div className="flex justify-center">
        <Logo />
      </div>
      {children}
    </main>
  );
}

function SessionPending({ label }: { label: string }) {
  return (
    <GateFrame>
      <div role="status" className="flex flex-col items-center gap-3 text-sm text-fg-muted">
        <Loader2 className="size-5 animate-spin text-accent" aria-hidden="true" />
        {label}
      </div>
    </GateFrame>
  );
}

function SessionError({
  reason,
  refreshAuth,
}: {
  reason: AuthErrorReason;
  refreshAuth: () => Promise<void>;
}) {
  const headingId = useId();
  const [pending, setPending] = useState(false);
  const [failedRetries, setFailedRetries] = useState(0);
  const inFlight = useRef(false); // state updates are async; this blocks a double click

  async function retry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    try {
      // Never rejects. Success renders the app, a 401 redirects to /login, and another
      // failure leaves this screen in place (this component is unmounted otherwise).
      await refreshAuth();
      setFailedRetries((n) => n + 1);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <GateFrame>
      <Card aria-labelledby={headingId} className="animate-fade-up p-5 sm:p-7">
        <div className="mb-4 grid size-10 place-items-center rounded-full bg-warning-soft text-warning">
          <CloudOff className="size-5" aria-hidden="true" />
        </div>
        <h1 id={headingId} className="text-xl font-semibold tracking-tight">
          We could not check your session
        </h1>
        <div role="alert" className="mt-1 mb-6 text-sm text-fg-muted">
          <p>{describeSessionError(reason)}</p>
          {failedRetries > 0 && !pending ? (
            <p className="mt-2 text-fg-subtle">Still not working. Please wait a moment and try again.</p>
          ) : null}
        </div>
        <form onSubmit={retry} className="flex flex-col">
          <SubmitButton busy={pending} busyText="Trying again…">
            Try again
          </SubmitButton>
        </form>
      </Card>
    </GateFrame>
  );
}
