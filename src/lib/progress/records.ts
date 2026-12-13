import type { OneRepMax, PersonalRecordItem } from "../../types/analytics.ts";
import { parseDecimal } from "../api/decimal.ts";
import { formatCalendarDateWithYear, formatWeightKg } from "../format.ts";

export type RecordMetricKind = "heaviest" | "oneRepMax" | "mostReps" | "unweightedReps";

/** One record, already formatted for display. */
export interface RecordMetric {
  kind: RecordMetricKind;
  label: string;
  value: string;
  detail: string;
  /** True for a calculated 1RM: the UI marks it as an estimate. */
  estimate: boolean;
}

/** One exercise with every record the backend has for it. Never empty. */
export interface ExerciseRecords {
  /** Unique in a list: the exercise id, or the lower-cased name for a deleted exercise. */
  key: string;
  name: string;
  /** The exercise's id, or null when it was deleted (its history remains). */
  exerciseId: number | null;
  /** The exercise was deleted; its history remains (the backend sends a null id). */
  removed: boolean;
  metrics: RecordMetric[];
}

function reps(count: number): string {
  return `${count} ${count === 1 ? "rep" : "reps"}`;
}

/** Formats a weight, but refuses a malformed one, so bad data becomes a load error, not "—". */
function weight(value: string): string {
  parseDecimal(value);
  return formatWeightKg(value);
}

function oneRepMax(record: OneRepMax): RecordMetric {
  const date = formatCalendarDateWithYear(record.date);
  const value = weight(record.value);
  // `estimated` is false only for a single rep, where the value is the weight actually lifted.
  if (!record.estimated) {
    return { kind: "oneRepMax", label: "1RM", value, detail: `Lifted for 1 rep · ${date}`, estimate: false };
  }
  return {
    kind: "oneRepMax",
    label: "Estimated 1RM",
    value,
    detail: `From ${weight(record.source_weight)} × ${record.source_reps} · ${date}`,
    estimate: true,
  };
}

/**
 * Turns the API's records into display data, in the API's order (latest activity first).
 * Missing records are left out: nothing is shown as 0. An exercise with no record at all is
 * dropped. A malformed date or weight throws, so the loader reports a normal error.
 *
 * Labels are careful about what the backend knows:
 * - best_reps_at_weight is the most reps in ONE weighted set, with the weight used in it;
 * - bodyweight_best_reps is the most reps in a set with no positive weight, which may be
 *   bodyweight or simply an unrecorded weight, so it never says "bodyweight".
 */
export function mapPersonalRecords(items: readonly PersonalRecordItem[]): ExerciseRecords[] {
  const result: ExerciseRecords[] = [];
  for (const item of items) {
    const metrics: RecordMetric[] = [];
    if (item.heaviest_weight) {
      const r = item.heaviest_weight;
      metrics.push({
        kind: "heaviest",
        label: "Heaviest weight",
        value: weight(r.weight),
        detail: `${reps(r.reps)} · ${formatCalendarDateWithYear(r.date)}`,
        estimate: false,
      });
    }
    if (item.estimated_1rm) metrics.push(oneRepMax(item.estimated_1rm));
    if (item.best_reps_at_weight) {
      const r = item.best_reps_at_weight;
      metrics.push({
        kind: "mostReps",
        label: "Most reps in a weighted set",
        value: reps(r.reps),
        detail: `With ${weight(r.weight)} · ${formatCalendarDateWithYear(r.date)}`,
        estimate: false,
      });
    }
    if (item.bodyweight_best_reps) {
      const r = item.bodyweight_best_reps;
      metrics.push({
        kind: "unweightedReps",
        label: "Most reps, no weight recorded",
        value: reps(r.reps),
        detail: formatCalendarDateWithYear(r.date),
        estimate: false,
      });
    }
    if (metrics.length === 0) continue;
    const removed = item.exercise_id === null;
    result.push({
      key: removed ? `removed:${item.exercise_name.toLowerCase()}` : `exercise:${item.exercise_id}`,
      name: item.exercise_name,
      exerciseId: item.exercise_id,
      removed,
      metrics,
    });
  }
  return result;
}

/** One entry of the exercise picker. */
export interface ExerciseOption {
  id: number;
  label: string;
}

/**
 * The exercises that can have a progress history: only live exercises (non-null id), in the
 * records' order (latest activity first). Two exercises with the same name get their id added
 * to the label, so they can be told apart; the id, never the name, identifies the choice.
 */
export function exerciseOptions(records: readonly ExerciseRecords[]): ExerciseOption[] {
  const live = records.flatMap((r) => (r.exerciseId === null ? [] : [{ id: r.exerciseId, name: r.name }]));
  const seen = new Map<string, number>();
  for (const { name } of live) seen.set(name.toLowerCase(), (seen.get(name.toLowerCase()) ?? 0) + 1);
  return live.map(({ id, name }) => ({
    id,
    label: (seen.get(name.toLowerCase()) ?? 0) > 1 ? `${name} (#${id})` : name,
  }));
}
