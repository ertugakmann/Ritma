/** Calendar-date helpers. Dates are "YYYY-MM-DD" strings; arithmetic is done in UTC so a
 *  daylight-saving change can never add or lose a day. */

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** The longest range the API accepts (inclusive), see backend MAX_RANGE_DAYS. */
export const MAX_RANGE_DAYS = 366;

/** The range choices offered in the UI. */
export const RANGE_PRESETS = [90, 180, 365] as const;
export type RangePreset = (typeof RANGE_PRESETS)[number];
export const DEFAULT_RANGE: RangePreset = 180;

/**
 * The calendar date at `instant` in an IANA timezone, e.g. "2026-12-13". This is what the
 * backend calls "today" for a user. The browser's own timezone plays no part: only the
 * instant (`now`) comes from the clock. Throws RangeError for an unknown timezone or an
 * invalid Date.
 */
export function localDateIn(timeZone: string, now: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const get = (type: string) => parts.find((p) => p.type === type)?.value;
  const [year, month, day] = [get("year"), get("month"), get("day")];
  if (!year || !month || !day) throw new RangeError(`Could not read a date in ${timeZone}`);
  return `${year}-${month}-${day}`;
}

/** `isoDate` moved by a whole number of days (negative goes back). Throws RangeError for anything
 *  that is not a real YYYY-MM-DD date. */
export function addDays(isoDate: string, days: number): string {
  const match = ISO_DATE.exec(isoDate);
  if (!match || !Number.isInteger(days)) throw new RangeError(`Not a YYYY-MM-DD date and whole days: ${isoDate}, ${days}`);
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const base = new Date(Date.UTC(year, month - 1, day));
  // Date.UTC rolls 2026-02-30 into March: a date that does not survive the round trip was not real.
  if (base.getUTCFullYear() !== year || base.getUTCMonth() !== month - 1 || base.getUTCDate() !== day) {
    throw new RangeError(`Not a real date: ${isoDate}`);
  }
  return new Date(base.getTime() + days * 86_400_000).toISOString().slice(0, 10);
}

/**
 * The last `days` calendar days ending today in the user's timezone, both ends included
 * ("to" is today, "from" is days - 1 earlier), ready for the API's from/to parameters.
 * Throws RangeError unless 1 <= days <= 366, the API's limit.
 */
export function dateRangeForDays(days: number, timeZone: string, now: Date): { from: string; to: string } {
  if (!Number.isInteger(days) || days < 1 || days > MAX_RANGE_DAYS) {
    throw new RangeError(`days must be a whole number from 1 to ${MAX_RANGE_DAYS}: ${days}`);
  }
  const to = localDateIn(timeZone, now);
  return { from: addDays(to, -(days - 1)), to };
}
