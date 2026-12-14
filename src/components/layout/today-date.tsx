"use client";

import { useAuth } from "@/lib/auth/auth-context";
import { formatHeaderDate } from "@/lib/header-date";
import { useNow } from "@/lib/use-now";

/**
 * Today's date in the signed-in user's timezone. The header is only rendered once AuthGuard has
 * confirmed a session, in the browser, so there is nothing to mismatch with server HTML. The
 * clock (see useNow) turns over at the user's midnight. An unknown
 * timezone shows the placeholder rather than a date in the wrong zone.
 */
export function TodayDate() {
  const auth = useAuth();
  const timeZone = auth.status === "authenticated" ? auth.user.timezone : null;
  const now = useNow(timeZone);

  const date = timeZone ? formatHeaderDate(timeZone, now) : null;
  if (!date) return <TodayDateFallback />;
  return (
    <time dateTime={date.iso} className="text-sm text-fg-muted">
      <span className="hidden sm:inline">{date.long}</span>
      <span className="sm:hidden">{date.short}</span>
    </time>
  );
}

export function TodayDateFallback() {
  return <span className="block h-4 w-16 rounded bg-surface-raised sm:w-36" aria-hidden="true" />;
}
