import type { Granularity } from "../../types/analytics.ts";
import { addDays } from "../dates.ts";
import { weekStart } from "../week.ts";

/** The range choices offered on the Analytics page. */
export const PERIOD_PRESETS: Record<Granularity, readonly number[]> = {
  week: [12, 26, 52],
  month: [6, 12, 24],
};

/** The backend's limit on periods in one request (MAX_PERIODS). */
export const MAX_PERIODS = 120;

export interface RangeChoice {
  granularity: Granularity;
  /** How many whole weeks or months to show, the current (incomplete) one included. */
  periods: number;
}

/** Weekly, 12 weeks. */
export const DEFAULT_CHOICE: RangeChoice = { granularity: "week", periods: 12 };

/** The choice made by switching to `granularity`: 12 weeks or 12 months. */
export function defaultChoiceFor(granularity: Granularity): RangeChoice {
  return { granularity, periods: 12 };
}

/** The first day of the month containing `isoDate`. Throws RangeError for a date that is not real. */
export function monthStart(isoDate: string): string {
  addDays(isoDate, 0); // validates the date strictly
  return `${isoDate.slice(0, 8)}01`;
}

/** The first day of the month `months` away from the month of `isoDate` (negative goes back). */
export function shiftMonths(isoDate: string, months: number): string {
  if (!Number.isInteger(months)) throw new RangeError(`months must be a whole number: ${months}`);
  const first = monthStart(isoDate);
  const index = Number(first.slice(0, 4)) * 12 + (Number(first.slice(5, 7)) - 1) + months;
  const year = Math.floor(index / 12);
  if (year < 1 || year > 9999) throw new RangeError(`Month out of range: ${isoDate} ${months}`);
  return `${String(year).padStart(4, "0")}-${String((index % 12) + 1).padStart(2, "0")}-01`;
}

/** The first day of the week (Monday) or month containing `isoDate`. */
export function periodStart(granularity: Granularity, isoDate: string): string {
  return granularity === "week" ? weekStart(isoDate) : monthStart(isoDate);
}

/**
 * The `from` and `to` to send for a choice. `to` is today in the user's timezone (pass the date
 * from localDateIn, never the browser's); `from` is the first day of the period `periods - 1`
 * before the one containing today. The backend widens both to whole periods, so the response has
 * exactly `periods` buckets and the last one is the current, still incomplete, week or month.
 * Throws RangeError unless 1 <= periods <= 120.
 */
export function periodRange(choice: RangeChoice, today: string): { from: string; to: string } {
  const { granularity, periods } = choice;
  if (granularity !== "week" && granularity !== "month") throw new RangeError(`Unknown granularity: ${granularity}`);
  if (!Number.isInteger(periods) || periods < 1 || periods > MAX_PERIODS) {
    throw new RangeError(`periods must be a whole number from 1 to ${MAX_PERIODS}: ${periods}`);
  }
  const from =
    granularity === "week" ? addDays(weekStart(today), -7 * (periods - 1)) : shiftMonths(today, -(periods - 1));
  return { from, to: today };
}

/** "12 weeks", "1 month". */
export function periodsText(granularity: Granularity, periods: number): string {
  return `${periods} ${granularity}${periods === 1 ? "" : "s"}`;
}
