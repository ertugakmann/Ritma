import { localDateIn } from "./dates.ts";

/**
 * The header's date in the user's timezone (an IANA name), never the browser's or server's.
 * Returns null for an unknown timezone or an invalid Date, so the caller can show nothing.
 */
export function formatHeaderDate(timeZone: string, now: Date): { iso: string; long: string; short: string } | null {
  try {
    const long = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone }).format(now);
    const short = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone }).format(now);
    return { iso: localDateIn(timeZone, now), long, short };
  } catch {
    return null;
  }
}
