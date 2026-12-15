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
  /** Text shown above the bar instead of `value` (e.g. "12.5K"). */
  valueLabel?: string;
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

/** Words for a period with its year, for descriptions: "Week of 28 Dec 2026", "Dec 2026". */
export function describePeriod(periodStart: string, granularity: Granularity): string {
  const date = toDate(periodStart);
  return granularity === "week" ? `Week of ${formatCalendarDateWithYear(periodStart)}` : monthYear.format(date);
}

const VALUE_CHAR_PX = 7; // average width of a 12px digit or letter, for the values above the bars
const AXIS_CHAR_PX = 6; // the same for the 10px axis labels
const LABEL_GAP_PX = 4; // clear space kept between two axis labels

/**
 * Whether bars show their value above them. With the chart's measured `width` (pixels; 0 when it is
 * not known yet) a value is shown when the widest one fits in its bar's share of the width.
 * Without a width: up to 7 bars have room for any label, up to 14 only for one or two characters.
 * A series too long for that relies on the bar descriptions and the text alternative instead.
 */
export function showBarValues(points: readonly Pick<BarChartPoint, "value" | "valueLabel">[], width = 0): boolean {
  const widest = Math.max(0, ...points.map((p) => (p.valueLabel ?? String(p.value)).length));
  if (width > 0) return points.length > 0 && widest * VALUE_CHAR_PX <= width / points.length;
  if (points.length <= 7) return true;
  return points.length <= 14 && widest <= 2;
}

/** Estimated pixel width of the widest axis label, for choosing which labels fit. */
export function axisLabelWidth(points: readonly Pick<BarChartPoint, "label">[]): number {
  return Math.max(0, ...points.map((p) => p.label.length)) * AXIS_CHAR_PX;
}

/**
 * Which bars get an axis label so that labels never overlap or leave the chart. `width` is the
 * chart's pixel width and `labelPx` the widest label. The first label sits flush left and the last
 * flush right (so neither spills past the edge), the others are centred under their bar. Ticks are
 * spread evenly, then any that would touch its neighbour is dropped; the newest bar's label is
 * always kept, even if that means dropping the one before it. Unmeasured (width 0) gives just the
 * first and last.
 */
export function labelIndexes(count: number, width: number, labelPx: number): number[] {
  if (count <= 0) return [];
  if (count === 1) return [0];
  const last = count - 1;
  const pitch = width / count;
  // Where a label's box starts and ends: flush with the edge at the ends, centred elsewhere.
  const box = (i: number): [number, number] =>
    i === 0 ? [0, labelPx] : i === last ? [width - labelPx, width] : [pitch * (i + 0.5) - labelPx / 2, pitch * (i + 0.5) + labelPx / 2];
  const clear = (a: number, b: number) => box(b)[0] >= box(a)[1] + LABEL_GAP_PX;

  const fit = Math.max(2, Math.floor(width / (labelPx + 2 * LABEL_GAP_PX)) + 1);
  const ticks = Math.min(count, fit);
  const wanted = new Set<number>();
  for (let i = 0; i < ticks; i += 1) wanted.add(Math.round((i * last) / (ticks - 1)));

  const kept = [0];
  for (const i of [...wanted].sort((a, b) => a - b)) {
    if (i !== 0 && i !== last && clear(kept[kept.length - 1], i)) kept.push(i);
  }
  while (kept.length > 1 && !clear(kept[kept.length - 1], last)) kept.pop();
  if (kept.length === 1 && width > 0 && !clear(0, last)) return [last]; // no room for two
  kept.push(last);
  return kept;
}

export interface SeriesPointInput {
  start: string;
  value: number;
}

/**
 * Bars for any measure, oldest first, all of `points` (the API already limits the range). The
 * last one is the current period and is described as "in progress", because it is incomplete.
 * `format` gives the full text of a value, `formatShort` the compact text above a bar. Which axis
 * labels fit is decided by the chart once it knows its width (labelIndexes).
 */
export function seriesChartPoints(
  points: readonly SeriesPointInput[],
  granularity: Granularity,
  format: (value: number) => string,
  formatShort: (value: number) => string,
  currentStart: string,
): BarChartPoint[] {
  return points.map((point) => {
    const isCurrent = point.start === currentStart;
    return {
      key: point.start,
      label: formatPeriodLabel(point.start, granularity),
      value: point.value,
      valueLabel: formatShort(point.value),
      description: `${describePeriod(point.start, granularity)}: ${format(point.value)}${isCurrent ? " (in progress)" : ""}`,
      isCurrent,
    };
  });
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
