/**
 * The header's date in the user's timezone (an IANA name), never the browser's or server's.
 * Returns null for an unknown timezone or an invalid Date, so the caller can show nothing.
 */
export function formatHeaderDate(timeZone: string, now: Date): { iso: string; long: string; short: string } | null {
  try {
    const long = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone }).format(now);
    const short = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone }).format(now);
    const parts = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone }).format(now);
    return { iso: parts, long, short };
  } catch {
    return null;
  }
}
