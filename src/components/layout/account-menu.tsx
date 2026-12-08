"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Loader2, LogOut, UserRound } from "lucide-react";
import { useLogout } from "@/components/auth/use-logout";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/cn";

/**
 * The avatar in the header: opens a small panel with the signed-in email and "Sign out".
 * A disclosure (button + panel), closed by Escape or a click outside.
 */
export function AccountMenu() {
  const auth = useAuth();
  const { signOut, pending, error } = useLogout();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const email = auth.status === "authenticated" ? auth.user.email : null;

  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      buttonRef.current?.focus();
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  async function onSignOut() {
    if (pending) return;
    const signedOut = await signOut();
    // If the panel was closed while the request ran, reopen it so the error is seen.
    if (!signedOut) setOpen(true);
  }

  return (
    <div ref={rootRef} className="relative shrink-0">
      {/*
        48px hit area around a 36px avatar. The negative margin keeps the layout footprint
        at 36px, so the header and the panel's position are unchanged; the inset focus ring
        sits just outside the visible avatar.
      */}
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls={panelId}
        aria-label="Account"
        className="group -m-1.5 grid size-12 place-items-center rounded-full focus-visible:-outline-offset-4"
      >
        <span
          className={cn(
            "grid size-9 place-items-center rounded-full border bg-surface-raised text-fg-muted transition-colors group-hover:text-fg",
            open ? "border-accent text-fg" : "border-border-strong",
          )}
        >
          {pending ? (
            <Loader2 className="size-[18px] animate-spin" aria-hidden="true" />
          ) : (
            <UserRound className="size-[18px]" aria-hidden="true" />
          )}
        </span>
      </button>

      {/* Announces the pending state even while the panel is closed. */}
      <span role="status" className="sr-only">
        {pending ? "Signing out" : ""}
      </span>

      <div
        id={panelId}
        hidden={!open}
        className="absolute top-full right-0 z-30 mt-2 w-64 max-w-[calc(100vw-2rem)] animate-fade-up rounded-card border border-border bg-surface p-2 shadow-lg shadow-black/40"
      >
        {email ? (
          <div className="px-3 pt-2 pb-3">
            <p className="text-label font-medium text-fg-subtle uppercase">Signed in as</p>
            <p className="mt-0.5 truncate text-sm font-medium text-fg" title={email}>
              {email}
            </p>
          </div>
        ) : null}
        <div className={cn("flex flex-col gap-2", email && "border-t border-border pt-2")}>
          {error ? (
            <p role="alert" className="rounded-control bg-danger-soft px-3 py-2.5 text-sm text-danger">
              {error}
            </p>
          ) : null}
          {/* aria-disabled rather than disabled, so keyboard focus is not lost mid-request. */}
          <button
            type="button"
            onClick={onSignOut}
            aria-disabled={pending}
            className="flex min-h-11 w-full items-center gap-3 rounded-control px-3 text-sm font-medium text-fg-muted transition-colors hover:bg-surface-raised hover:text-fg aria-disabled:cursor-progress aria-disabled:opacity-70"
          >
            {pending ? (
              <Loader2 className="size-[18px] animate-spin" aria-hidden="true" />
            ) : (
              <LogOut className="size-[18px]" aria-hidden="true" />
            )}
            {pending ? "Signing out…" : error ? "Try signing out again" : "Sign out"}
          </button>
        </div>
      </div>
    </div>
  );
}
