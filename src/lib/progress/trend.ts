import type { ProgressPoint } from "../../types/analytics.ts";
import { parseDecimal, parseNullableDecimal } from "../api/decimal.ts";
import { formatCalendarDateWithYear, formatWeightKg } from "../format.ts";

export type TrendMetric = "weight" | "reps";

/** One completed session, ready to plot and to list. */
export interface TrendPoint {
  /** The session id: unique, so two sessions on one date stay two points. */
  key: string;
  date: string;
  /** What is plotted: kilograms for "weight", repetitions for "reps". */
  value: number;
  /** The plotted value as text with its unit, e.g. "62.5 kg" or "12 reps". */
  valueText: string;
  /** Short axis label for the date, e.g. "13 Dec". */
  xLabel: string;
  /** Other facts about the session straight from the API (sets, volume, estimated 1RM). */
  extras: string[];
  /** Full sentence for screen readers and tooltips. */
  description: string;
}

export interface Trend {
  metric: TrendMetric;
  unit: "kg" | "reps";
  points: TrendPoint[];
  /** Sessions left out of a weight chart because they have no weighted set. */
  withoutWeight: number;
  /** True when the sessions span two calendar years, so their axis labels include the year. */
  showYear: boolean;
}

const dayMonth = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 20 });

function reps(count: number): string {
  return `${count} ${count === 1 ? "rep" : "reps"}`;
}

function toDate(isoDate: string): Date {
  const date = new Date(`${isoDate}T00:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDate) || Number.isNaN(date.getTime())) {
    throw new RangeError(`Not a YYYY-MM-DD date: ${JSON.stringify(isoDate)}`);
  }
  return date;
}

function checkCount(name: string, value: number): void {
  if (!Number.isInteger(value) || value < 0) throw new RangeError(`${name} must be a whole number: ${value}`);
}

/**
 * Turns one exercise's session history into plottable points.
 *
 * Metric, decided once for the whole list: top weight if at least one session has one,
 * otherwise best reps. In a weight chart a session with no weighted set has nothing to plot,
 * so it is counted in `withoutWeight` instead of being drawn as 0.
 *
 * Order: oldest first. The API already sends that order; a stable sort by date keeps it if
 * not, and two sessions on one date stay separate, in the order given.
 * Nothing is recalculated: values come from the API's strings. A malformed date, weight or
 * count throws, so the caller can show an error instead of a wrong chart. Empty input gives null.
 */
export function buildTrend(sessions: readonly ProgressPoint[]): Trend | null {
  if (sessions.length === 0) return null;
  const ordered = sessions
    .map((session, index) => ({ session, index, time: toDate(session.date).getTime() }))
    .sort((a, b) => a.time - b.time || a.index - b.index)
    .map((entry) => entry.session);

  const metric: TrendMetric = ordered.some((s) => s.top_weight !== null) ? "weight" : "reps";
  const first = toDate(ordered[0].date);
  const last = toDate(ordered[ordered.length - 1].date);
  const showYear = first.getUTCFullYear() !== last.getUTCFullYear();

  const points: TrendPoint[] = [];
  let withoutWeight = 0;
  for (const s of ordered) {
    checkCount("best_reps", s.best_reps);
    checkCount("total_sets", s.total_sets);
    checkCount("session_id", s.session_id);
    const topWeight = parseNullableDecimal(s.top_weight);
    const volume = parseNullableDecimal(s.volume_kg);
    if (metric === "weight" && topWeight === null) {
      withoutWeight += 1;
      continue;
    }
    const value = metric === "weight" ? (topWeight as number) : s.best_reps;
    const valueText = metric === "weight" ? formatWeightKg(s.top_weight) : reps(s.best_reps);
    const extras = [`${s.total_sets} ${s.total_sets === 1 ? "set" : "sets"}`];
    if (metric === "weight") extras.push(`Most reps in a set: ${s.best_reps}`);
    if (volume !== null) extras.push(`Volume ${formatWeightKg(s.volume_kg)}`);
    if (s.estimated_1rm) {
      parseDecimal(s.estimated_1rm.value);
      extras.push(`${s.estimated_1rm.estimated ? "Estimated 1RM ≈" : "1RM"} ${formatWeightKg(s.estimated_1rm.value)}`);
    }
    const date = toDate(s.date);
    points.push({
      key: String(s.session_id),
      date: s.date,
      value,
      valueText,
      xLabel: showYear ? formatCalendarDateWithYear(s.date) : dayMonth.format(date),
      extras,
      description: `${formatCalendarDateWithYear(s.date)}: ${valueText}`,
    });
  }
  return { metric, unit: metric === "weight" ? "kg" : "reps", points, withoutWeight, showYear };
}

// --- chart geometry (pure, so it can be tested without a browser) ---------------------------

/**
 * The vertical range to draw, with breathing room. A flat series (or one point) is centred
 * by padding both sides; a non-negative series never dips below zero.
 */
export function valueDomain(values: readonly number[]): { min: number; max: number } {
  if (values.length === 0) throw new RangeError("valueDomain needs at least one value");
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const pad = lo === hi ? Math.max(Math.abs(lo) * 0.1, 1) : (hi - lo) * 0.1;
  return { min: lo >= 0 ? Math.max(0, lo - pad) : lo - pad, max: hi + pad };
}

/** Pixel y for a value: `top` for the domain's max, `top + height` for its min. */
export function scaleY(value: number, domain: { min: number; max: number }, top: number, height: number): number {
  const span = domain.max - domain.min;
  return span === 0 ? top + height / 2 : top + (1 - (value - domain.min) / span) * height;
}

/** Pixel x for point `index` of `count`, evenly spaced; a single point sits in the middle. */
export function scaleX(index: number, count: number, left: number, width: number): number {
  return count <= 1 ? left + width / 2 : left + (index / (count - 1)) * width;
}

/**
 * Which points get a date label so labels never overlap: as many as fit at `minSpacing`
 * pixels apart, always including the first and last, evenly spread.
 */
export function xTickIndexes(count: number, plotWidth: number, minSpacing: number): number[] {
  if (count <= 0) return [];
  if (count === 1) return [0];
  const fit = Math.max(2, Math.floor(plotWidth / minSpacing) + 1);
  const ticks = Math.min(count, fit);
  const indexes = new Set<number>();
  for (let i = 0; i < ticks; i += 1) indexes.add(Math.round((i * (count - 1)) / (ticks - 1)));
  return [...indexes];
}

/** The highest and lowest plotted values, which label the vertical axis. A flat series has one. */
export function yTickValues(values: readonly number[]): number[] {
  if (values.length === 0) return [];
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  return lo === hi ? [hi] : [hi, lo];
}

export function formatAxisValue(value: number): string {
  return number.format(value);
}
