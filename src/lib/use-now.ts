"use client";

import { useEffect, useState } from "react";
import { localDateIn } from "./dates.ts";

/** The calendar date at `instant` in `timeZone`, or null when the timezone cannot be read. */
function dayOf(timeZone: string | null, instant: Date): string | null {
  if (!timeZone) return null;
  try {
    return localDateIn(timeZone, instant);
  } catch {
    return null;
  }
}

/**
 * Keeps `prev` unless the user's calendar date has changed by `next`, in which case it is `next`.
 * Returning the same object means React does not re-render, so a consumer that only cares about
 * the date is re-rendered once a day, not once a minute. With an unreadable timezone nothing can
 * be told, so the clock is left alone.
 */
export function advanceNow(prev: Date, next: Date, timeZone: string | null): Date {
  const before = dayOf(timeZone, prev);
  const after = dayOf(timeZone, next);
  return before !== null && after !== null && before !== after ? next : prev;
}

/**
 * A Date that is replaced when the day changes in the user's timezone (checked once a minute, and
 * whenever the page returns to view), so "today" and "yesterday" are right at the user's midnight
 * without the page being reloaded.
 */
export function useNow(timeZone: string | null): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const check = () => setNow((prev) => advanceNow(prev, new Date(), timeZone));
    // Also right away: a page the router kept alive while hidden has no timer running, so on
    // return it may be days behind. Same date means the same Date object, so no re-render.
    check();
    const timer = setInterval(check, 60_000);
    return () => clearInterval(timer);
  }, [timeZone]);
  return now;
}
