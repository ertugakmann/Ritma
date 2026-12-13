import { addDays, localDateIn } from "./dates.ts";

/** Monday first, matching the backend's weekday numbers (0 = Monday ... 6 = Sunday). */
export const WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;
export const WEEKDAY_SHORT_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

/**
 * The weekday of a calendar date, 0 = Monday ... 6 = Sunday. Calendar arithmetic in UTC, so
 * neither the browser's timezone nor daylight saving can change the answer. Throws RangeError
 * for anything that is not a real YYYY-MM-DD date.
 */
export function weekdayIndex(isoDate: string): number {
  addDays(isoDate, 0); // validates the date strictly
  return (new Date(`${isoDate}T00:00:00Z`).getUTCDay() + 6) % 7;
}

/** The Monday of the week containing `isoDate`. */
export function weekStart(isoDate: string): string {
  return addDays(isoDate, -weekdayIndex(isoDate));
}

/** The seven dates, Monday to Sunday, of the week containing `isoDate`. */
export function weekDates(isoDate: string): string[] {
  const start = weekStart(isoDate);
  return Array.from({ length: 7 }, (_, i) => addDays(start, i));
}

export interface CurrentWeek {
  /** Today in the user's timezone. */
  today: string;
  /** Today's weekday, 0 = Monday. */
  weekday: number;
  /** The Monday of this week. */
  start: string;
  /** Monday to Sunday. */
  dates: string[];
}

/**
 * This week as the user sees it. "Today" is the date in the user's IANA timezone at the instant
 * `now` (the browser's own timezone is never used), so the week turns over at the user's midnight.
 * Throws RangeError for an unknown timezone or an invalid Date.
 */
export function currentWeek(timeZone: string, now: Date): CurrentWeek {
  const today = localDateIn(timeZone, now);
  const dates = weekDates(today);
  return { today, weekday: weekdayIndex(today), start: dates[0], dates };
}
