import type { FrequencyBucket, Granularity } from "../../types/analytics.ts";
import { formatCalendarDateWithYear } from "../format.ts";

/** One bar of a BarChart. Plain data, so it can be built and tested without React. */
export interface BarChartPoint {
  /** Unique within a chart (the bucket's period_start). */
  key: string;
  /** Short axis label such as "28 Dec". */
  label: string;
  value: number;
  /** Full sentence for screen readers, with the year, e.g. "Week of 28 Dec 2026: 2 sessions". */
  description: string;
  isCurrent: boolean;
}

// UTC, because period_start is a calendar date: a local-time Date would drift a day in some zones.
const dayMonth = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const monthOnly = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });

function toDate(periodStart: string): Date {
  const date = new Date(`${periodStart}T00:00:00Z`);
  // Never turn a bad date into "Invalid Date" on screen: fail so the caller shows an error.
  if (!/^\d{4}-\d{2}-\d{2}$/.test(periodStart) || Number.isNaN(date.getTime())) {
    throw new RangeError(`Not a YYYY-MM-DD date: ${JSON.stringify(periodStart)}`);
  }
  return date;
}

/**
 * Axis label for a period. Weeks show their Monday ("28 Dec"). Months show the month name,
 * and January also shows its year ("Jan 2027") so a window that crosses New Year is clear.
 */
export function formatPeriodLabel(periodStart: string, granularity: Granularity): string {
  const date = toDate(periodStart);
  if (granularity === "week") return dayMonth.format(date);
  return date.getUTCMonth() === 0 ? monthYear.format(date) : monthOnly.format(date);
}

function describeSessions(count: number): string {
  return `${count} ${count === 1 ? "session" : "sessions"}`;
}

/**
 * The newest `count` buckets of a workout-frequency response (the API sends oldest first),
 * as chart bars. The last bucket is the current period. Fewer buckets than `count` are all kept.
 */
export function frequencyChartPoints(
  buckets: readonly FrequencyBucket[],
  granularity: Granularity,
  count: number,
): BarChartPoint[] {
  if (!Number.isInteger(count) || count < 1) {
    throw new RangeError(`count must be a positive integer: ${count}`);
  }
  const shown = buckets.slice(-count);
  return shown.map((bucket, index) => {
    const date = toDate(bucket.period_start); // also rejects a malformed date
    const period =
      granularity === "week"
        ? `Week of ${formatCalendarDateWithYear(bucket.period_start)}`
        : monthYear.format(date);
    return {
      key: bucket.period_start,
      label: formatPeriodLabel(bucket.period_start, granularity),
      value: bucket.sessions,
      description: `${period}: ${describeSessions(bucket.sessions)}`,
      isCurrent: index === shown.length - 1,
    };
  });
}
