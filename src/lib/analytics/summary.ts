import type { Granularity } from "../../types/analytics.ts";
import { periodStart } from "./ranges.ts";

/** One week or month of one measure (sessions, seconds or kilograms). */
export interface SeriesPoint {
  /** The Monday of the week, or the first day of the month. */
  start: string;
  value: number;
}

export interface Comparison {
  /** The last complete period. */
  latest: number;
  /** The complete period before it. */
  previous: number;
  change: number;
  /** Whole percent of `previous`; null when `previous` is 0 (a percentage would be meaningless). */
  percent: number | null;
}

export interface SeriesSummary {
  /** Everything in the range, the current incomplete period included. */
  total: number;
  /** The period containing today, or null when the series does not reach it. */
  current: SeriesPoint | null;
  /** Number of complete periods: those before the current one. */
  completeCount: number;
  /** Mean over the complete periods only (an unfinished one would drag it down); null with none. */
  average: number | null;
  /** The highest period, null when it is 0 or fewer than two periods have any activity. */
  best: SeriesPoint | null;
  /** The last complete period against the one before it; null with fewer than two complete ones. */
  comparison: Comparison | null;
}

/** Rounds to `decimals` places, half away from zero, without float noise (values are never negative). */
export function roundTo(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round((value + Number.EPSILON) * factor) / factor;
}

/** How a latest value compares with the previous one. A zero previous value gives no percentage. */
export function compare(latest: number, previous: number): Comparison {
  const change = latest - previous;
  return { latest, previous, change, percent: previous > 0 ? Math.round((change / previous) * 100) : null };
}

/**
 * Totals and comparisons for a series, oldest first. `today` is the user's local date.
 *
 * Complete periods are those that started before the period containing today. The current one is
 * still running, so it is never averaged or compared (a Wednesday is not "down 60%" on a whole
 * week): the comparison is the last complete period against the one before it, and the current
 * one is reported on its own. `averageDecimals` rounds the average to a sensible precision.
 */
export function summarizeSeries(
  points: readonly SeriesPoint[],
  granularity: Granularity,
  today: string,
  averageDecimals = 1,
): SeriesSummary {
  const currentStart = periodStart(granularity, today);
  const complete = points.filter((p) => p.start < currentStart);
  const current = points.find((p) => p.start === currentStart) ?? null;

  const total = points.reduce((sum, p) => sum + p.value, 0);
  const average =
    complete.length === 0 ? null : roundTo(complete.reduce((s, p) => s + p.value, 0) / complete.length, averageDecimals);

  let best: SeriesPoint | null = null;
  for (const point of points) {
    // `>=` so that of equal periods the most recent one is the best.
    if (point.value > 0 && (best === null || point.value >= best.value)) best = point;
  }
  const active = points.filter((p) => p.value > 0).length;

  const comparison =
    complete.length >= 2 ? compare(complete[complete.length - 1].value, complete[complete.length - 2].value) : null;

  return { total, current, completeCount: complete.length, average, best: active >= 2 ? best : null, comparison };
}
