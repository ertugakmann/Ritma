import type { FrequencyBucket, Granularity, VolumeBucket } from "../../types/analytics.ts";
import { parseDecimal } from "../api/decimal.ts";
import { describePeriod, seriesChartPoints } from "./chart-data.ts";
import type { BarChartPoint } from "./chart-data.ts";
import {
  formatDuration,
  formatDurationShort,
  formatSessions,
  formatSessionsShort,
  formatVolume,
  formatVolumeShort,
} from "./format.ts";
import { periodStart } from "./ranges.ts";
import { summarizeSeries } from "./summary.ts";
import type { Comparison, SeriesPoint } from "./summary.ts";

/** How one measure is named and written. */
export interface MetricSpec {
  /** "Sessions", "Training time", "Volume". */
  name: string;
  format: (value: number) => string;
  formatShort: (value: number) => string;
  /** Decimals kept in the per-period average. */
  averageDecimals: number;
}

export const SESSIONS: MetricSpec = {
  name: "Sessions",
  format: formatSessions,
  formatShort: formatSessionsShort,
  averageDecimals: 1,
};
export const TRAINING_TIME: MetricSpec = {
  name: "Training time",
  format: formatDuration,
  formatShort: formatDurationShort,
  averageDecimals: 0,
};
export const VOLUME: MetricSpec = {
  name: "Volume",
  format: formatVolume,
  formatShort: formatVolumeShort,
  averageDecimals: 0,
};

export interface MetricRow {
  key: string;
  /** "Week of 14 Dec 2026". */
  label: string;
  valueText: string;
  isCurrent: boolean;
}

export type ChangeDirection = "up" | "down" | "same";

/** Everything a card shows for one measure, already worded, so the component only lays it out. */
export interface MetricView {
  points: BarChartPoint[];
  /** Newest first, for the text alternative to the chart. */
  rows: MetricRow[];
  /** Nothing at all in the range: the chart is replaced by an empty state. */
  isEmpty: boolean;
  totalText: string;
  /** The running period, e.g. "This week so far: 2 sessions"; it is incomplete, so it is kept apart. */
  currentText: string | null;
  averageText: string | null;
  bestText: string | null;
  comparisonText: string | null;
  comparisonDirection: ChangeDirection | null;
  chartLabel: string;
  /** One sentence for screen readers. */
  summary: string;
}

function comparisonView(
  comparison: Comparison,
  noun: string,
  format: (value: number) => string,
): { text: string; direction: ChangeDirection } {
  const { latest, previous, change, percent } = comparison;
  const last = `Last ${noun}: ${format(latest)}`;
  const before = `the ${noun} before`;
  if (change === 0) return { text: `${last}, the same as ${before}.`, direction: "same" };
  const direction: ChangeDirection = change > 0 ? "up" : "down";
  // Never a percentage of zero: say what it rose from instead.
  if (percent === null) return { text: `${last}, up from ${format(previous)} ${before}.`, direction };
  const size = Math.abs(percent) < 1 ? "slightly" : `${Math.abs(percent)}%`;
  return { text: `${last}, ${direction} ${size} on ${before} (${format(previous)}).`, direction };
}

/**
 * Builds the card for one measure from its per-period series (oldest first, as the API sends it).
 * `today` is the user's local date. Throws RangeError for a malformed period date, so the caller
 * can turn it into a load error instead of rendering garbage.
 */
export function buildMetricView(
  spec: MetricSpec,
  points: readonly SeriesPoint[],
  granularity: Granularity,
  today: string,
): MetricView {
  const noun = granularity;
  const currentStart = periodStart(granularity, today);
  const summary = summarizeSeries(points, granularity, today, spec.averageDecimals);
  const bars = seriesChartPoints(points, granularity, spec.format, spec.formatShort, currentStart);

  const rows = points
    .map((p) => ({
      key: p.start,
      label: describePeriod(p.start, granularity),
      valueText: spec.format(p.value),
      isCurrent: p.start === currentStart,
    }))
    .reverse();

  const change = summary.comparison ? comparisonView(summary.comparison, noun, spec.format) : null;
  const totalText = spec.format(summary.total);
  const chartLabel = `${spec.name} per ${noun}`;
  const first = rows[rows.length - 1];
  const last = rows[0];

  return {
    points: bars,
    rows,
    isEmpty: summary.total === 0,
    totalText,
    currentText: summary.current ? `This ${noun} so far: ${spec.format(summary.current.value)}` : null,
    averageText:
      summary.average === null
        ? null
        : `Average ${spec.format(summary.average)} per ${noun} over the last ${summary.completeCount} full ${noun}${summary.completeCount === 1 ? "" : "s"}`,
    bestText: summary.best
      ? `Best ${noun}: ${spec.format(summary.best.value)}, ${describePeriod(summary.best.start, granularity)}${summary.best.start === currentStart ? " (in progress)" : ""}`
      : null,
    comparisonText: change?.text ?? null,
    comparisonDirection: change?.direction ?? null,
    chartLabel,
    summary: first
      ? `${chartLabel}: ${points.length} ${noun}s from ${first.label} to ${last.label}, ${totalText} in total.`
      : `${chartLabel}: no data.`,
  };
}

function whole(name: string, value: number): number {
  if (!Number.isSafeInteger(value) || value < 0) throw new RangeError(`${name} must be a whole number of 0 or more: ${value}`);
  return value;
}

/** The sessions and training-time cards, from one workout-frequency response. */
export function frequencyViews(buckets: readonly FrequencyBucket[], granularity: Granularity, today: string) {
  return {
    sessions: buildMetricView(
      SESSIONS,
      buckets.map((b) => ({ start: b.period_start, value: whole("sessions", b.sessions) })),
      granularity,
      today,
    ),
    time: buildMetricView(
      TRAINING_TIME,
      buckets.map((b) => ({ start: b.period_start, value: whole("training_seconds", b.training_seconds) })),
      granularity,
      today,
    ),
  };
}

/** The volume card, from one training-volume response. Volumes are decimal strings, never floats. */
export function volumeView(buckets: readonly VolumeBucket[], granularity: Granularity, today: string): MetricView {
  return buildMetricView(
    VOLUME,
    buckets.map((b) => {
      const value = parseDecimal(b.volume_kg);
      if (value < 0) throw new RangeError(`volume_kg must not be negative: ${b.volume_kg}`);
      return { start: b.period_start, value };
    }),
    granularity,
    today,
  );
}
