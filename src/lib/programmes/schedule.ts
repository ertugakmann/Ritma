import type { ProgrammeDayResponse, PlannedExerciseResponse } from "../../types/workouts.ts";
import { parseDecimal } from "../api/decimal.ts";
import { formatWeightKg } from "../format.ts";
import { WEEKDAY_NAMES } from "../week.ts";

/** A planned exercise, formatted for display. */
export interface ScheduleExercise {
  id: number;
  name: string;
  /** "3 × 8". */
  sets: string;
  /** "60 kg", or null when no target weight is set. */
  weight: string | null;
  /** "1 min 30 s", or null when there is no rest time (or zero). */
  rest: string | null;
}

export interface ScheduleDay {
  id: number;
  name: string;
  exercises: ScheduleExercise[];
}

/** One weekday of the programme: a training day, or a rest day when `day` is null. */
export interface ScheduleRow {
  /** 0 = Monday ... 6 = Sunday. */
  weekday: number;
  weekdayName: string;
  day: ScheduleDay | null;
}

/** A rest time as text: "45 s", "2 min", "1 min 30 s". */
export function formatRest(seconds: number): string {
  if (!Number.isInteger(seconds) || seconds < 0) throw new RangeError(`Not a rest time in seconds: ${seconds}`);
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest === 0 ? `${minutes} min` : `${minutes} min ${rest} s`;
}

function describeExercise(planned: PlannedExerciseResponse): ScheduleExercise {
  if (!Number.isInteger(planned.target_sets) || !Number.isInteger(planned.target_reps)) {
    throw new RangeError("A planned exercise needs whole sets and reps");
  }
  if (planned.target_weight !== null) parseDecimal(planned.target_weight); // refuse a malformed weight
  return {
    id: planned.id,
    name: planned.exercise.name,
    sets: `${planned.target_sets} × ${planned.target_reps}`,
    weight: planned.target_weight === null ? null : formatWeightKg(planned.target_weight),
    // A rest of 0 says nothing useful, so it is not shown.
    rest: planned.rest_seconds === null || planned.rest_seconds === 0 ? null : formatRest(planned.rest_seconds),
  };
}

/**
 * The programme's week as seven rows, Monday first. A weekday the programme does not list is a
 * rest day. Exercises are put in `position` order (a stable sort, so equal positions keep the
 * order given). A weekday outside 0-6, listed twice, or a malformed value throws, so the caller
 * can show an error instead of a wrong schedule. The input is not changed.
 */
export function buildWeekSchedule(days: readonly ProgrammeDayResponse[]): ScheduleRow[] {
  const byWeekday = new Map<number, ProgrammeDayResponse>();
  for (const day of days) {
    if (!Number.isInteger(day.day_of_week) || day.day_of_week < 0 || day.day_of_week > 6) {
      throw new RangeError(`day_of_week must be 0-6: ${day.day_of_week}`);
    }
    if (byWeekday.has(day.day_of_week)) throw new RangeError(`Weekday listed twice: ${day.day_of_week}`);
    byWeekday.set(day.day_of_week, day);
  }
  return WEEKDAY_NAMES.map((weekdayName, weekday) => {
    const day = byWeekday.get(weekday);
    if (!day) return { weekday, weekdayName, day: null };
    const exercises = day.exercises
      .map((planned, index) => ({ planned, index }))
      .sort((a, b) => a.planned.position - b.planned.position || a.index - b.index)
      .map(({ planned }) => describeExercise(planned));
    return { weekday, weekdayName, day: { id: day.id, name: day.name, exercises } };
  });
}
