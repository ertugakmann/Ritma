"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth/auth-context";
import { formatHeaderDate } from "@/lib/header-date";

/**
 * Today's date in the signed-in user's timezone. The header is only rendered once AuthGuard has
 * confirmed a session, in the browser, so there is nothing to mismatch with server HTML. The
 * clock is re-read every minute so the date turns over at the user's midnight. An unknown
 * timezone shows the placeholder rather than a date in the wrong zone.
 */
export function TodayDate() {
  const auth = useAuth();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);

  const date = auth.status === "authenticated" ? formatHeaderDate(auth.user.timezone, now) : null;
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
