import type {
  PlannedExerciseInput,
  ProgrammeDayInput,
  ProgrammeDayResponse,
  ScheduleInput,
} from "../../types/workouts.ts";
import { parseDecimal } from "../api/decimal.ts";
import { MAX_EXERCISES_PER_DAY } from "../api/programmes.ts";
import { parseWeightInput } from "../workout/sets.ts";
import type { Parsed } from "../workout/sets.ts";
import { parseName } from "./names.ts";

/**
 * The weekly schedule as the editor holds it, and everything that turns it into the request
 * PUT /programmes/{id}/schedule accepts (backend/app/schemas/programme.py).
 *
 * The draft keeps what the user TYPED (text), so half-finished input is never lost or "fixed".
 * Nothing is rounded: a weight is a decimal string built from the digits typed, and a value the
 * backend would refuse is reported, never trimmed. All functions return new objects.
 */

export { MAX_EXERCISES_PER_DAY };
export const MAX_SETS = 20;
export const MAX_REPS = 100;
export const MAX_REST_SECONDS = 3600;
export const DEFAULT_DAY_NAME = "Workout";
const DEFAULT_SETS = "3";
const DEFAULT_REPS = "8";

export interface DraftExercise {
  /** Identifies the row in the editor only (never sent). Stable while the row is moved. */
  key: string;
  exerciseId: number;
  name: string;
  sets: string;
  reps: string;
  /** kg, as typed; blank = no target weight. */
  weight: string;
  /** Seconds, as typed; blank = no rest time. */
  rest: string;
}

export interface DraftDay {
  name: string;
  /** In the order they will be done: the position the backend stores. */
  exercises: DraftExercise[];
}

/** Seven entries, Monday first: the index IS the backend's weekday (0 = Monday ... 6 = Sunday). A null is a rest day. */
export type DraftWeek = readonly (DraftDay | null)[];

export type ExerciseField = "sets" | "reps" | "weight" | "rest";

let nextKey = 1;
const newKey = () => `row-${nextKey++}`;

export function emptyWeek(): DraftWeek {
  return Array.from({ length: 7 }, () => null);
}

/** "62.50" -> "62.5", "60.00" -> "60": trailing zeros are dropped as text, the value is untouched. */
export function trimDecimalZeros(text: string): string {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/**
 * The draft for a saved schedule. Exercises are put in `position` order (a stable sort). A weekday
 * outside 0-6, listed twice, or a malformed number throws, so the caller can show an error instead
 * of an editor that would save something different.
 */
export function draftFromSchedule(days: readonly ProgrammeDayResponse[]): DraftWeek {
  const week: (DraftDay | null)[] = [...emptyWeek()];
  for (const day of days) {
    if (!Number.isInteger(day.day_of_week) || day.day_of_week < 0 || day.day_of_week > 6) {
      throw new RangeError(`day_of_week must be 0-6: ${day.day_of_week}`);
    }
    if (week[day.day_of_week] !== null) throw new RangeError(`Weekday listed twice: ${day.day_of_week}`);
    const exercises = day.exercises
      .map((planned, index) => ({ planned, index }))
      .sort((a, b) => a.planned.position - b.planned.position || a.index - b.index)
      .map(({ planned }): DraftExercise => {
        if (!Number.isInteger(planned.target_sets) || !Number.isInteger(planned.target_reps)) {
          throw new RangeError("A planned exercise needs whole sets and reps");
        }
        if (planned.target_weight !== null) parseDecimal(planned.target_weight);
        if (planned.rest_seconds !== null && !Number.isInteger(planned.rest_seconds)) {
          throw new RangeError("Rest must be whole seconds");
        }
        return {
          key: newKey(),
          exerciseId: planned.exercise.id,
          name: planned.exercise.name,
          sets: String(planned.target_sets),
          reps: String(planned.target_reps),
          weight: planned.target_weight === null ? "" : trimDecimalZeros(planned.target_weight),
          rest: planned.rest_seconds === null ? "" : String(planned.rest_seconds),
        };
      });
    week[day.day_of_week] = { name: day.name, exercises };
  }
  return week;
}

// --- editing -------------------------------------------------------------------------------------------

function checkWeekday(weekday: number): void {
  if (!Number.isInteger(weekday) || weekday < 0 || weekday > 6) throw new RangeError(`weekday must be 0-6: ${weekday}`);
}

function withDay(week: DraftWeek, weekday: number, change: (day: DraftDay) => DraftDay): DraftWeek {
  checkWeekday(weekday);
  const day = week[weekday];
  if (day === null) throw new RangeError(`Weekday ${weekday} is a rest day`);
  return week.map((d, i) => (i === weekday ? change(day) : d));
}

/** Turns a rest day into a training day with no exercises. A day that already trains is left alone. */
export function addTrainingDay(week: DraftWeek, weekday: number, name: string = DEFAULT_DAY_NAME): DraftWeek {
  checkWeekday(weekday);
  if (week[weekday] !== null) return week;
  return week.map((d, i) => (i === weekday ? { name, exercises: [] } : d));
}

/** Turns a training day back into a rest day, dropping its exercises. */
export function removeTrainingDay(week: DraftWeek, weekday: number): DraftWeek {
  checkWeekday(weekday);
  return week.map((d, i) => (i === weekday ? null : d));
}

export function setDayName(week: DraftWeek, weekday: number, name: string): DraftWeek {
  return withDay(week, weekday, (day) => ({ ...day, name }));
}

/** Appends an exercise with default targets (3 × 8). Throws RangeError past the 30-per-day limit. */
export function addExercise(
  week: DraftWeek,
  weekday: number,
  exercise: { id: number; name: string },
): DraftWeek {
  return withDay(week, weekday, (day) => {
    if (day.exercises.length >= MAX_EXERCISES_PER_DAY) {
      throw new RangeError(`At most ${MAX_EXERCISES_PER_DAY} exercises per day`);
    }
    const row: DraftExercise = {
      key: newKey(),
      exerciseId: exercise.id,
      name: exercise.name,
      sets: DEFAULT_SETS,
      reps: DEFAULT_REPS,
      weight: "",
      rest: "",
    };
    return { ...day, exercises: [...day.exercises, row] };
  });
}

export function removeExercise(week: DraftWeek, weekday: number, key: string): DraftWeek {
  return withDay(week, weekday, (day) => ({ ...day, exercises: day.exercises.filter((e) => e.key !== key) }));
}

/** Moves one exercise a place earlier (-1) or later (1). At either end it stays where it is. */
export function moveExercise(week: DraftWeek, weekday: number, key: string, direction: -1 | 1): DraftWeek {
  return withDay(week, weekday, (day) => {
    const from = day.exercises.findIndex((e) => e.key === key);
    const to = from + direction;
    if (from === -1 || to < 0 || to >= day.exercises.length) return day;
    const exercises = [...day.exercises];
    [exercises[from], exercises[to]] = [exercises[to], exercises[from]];
    return { ...day, exercises };
  });
}

export function setExerciseField(
  week: DraftWeek,
  weekday: number,
  key: string,
  field: ExerciseField,
  value: string,
): DraftWeek {
  return withDay(week, weekday, (day) => ({
    ...day,
    exercises: day.exercises.map((e) => (e.key === key ? { ...e, [field]: value } : e)),
  }));
}

/** Everything that matters for saving, without the row keys: two drafts with the same signature save the same schedule. */
function signature(week: DraftWeek): string {
  return JSON.stringify(
    week.map((day) =>
      day === null
        ? null
        : [day.name.trim(), day.exercises.map((e) => [e.exerciseId, e.sets.trim(), e.reps.trim(), e.weight.trim(), e.rest.trim()])],
    ),
  );
}

/** True when `draft` would save something different from `baseline`. */
export function isDirty(draft: DraftWeek, baseline: DraftWeek): boolean {
  return signature(draft) !== signature(baseline);
}

// --- validation ------------------------------------------------------------------------------------------

function parseWholeNumber(text: string, what: string, min: number, max: number, required: true): Parsed<number>;
function parseWholeNumber(text: string, what: string, min: number, max: number, required: false): Parsed<number | null>;
function parseWholeNumber(text: string, what: string, min: number, max: number, required: boolean): Parsed<number | null> {
  const value = text.trim();
  if (value === "") return required ? { ok: false, message: `Enter the ${what}.` } : { ok: true, value: null };
  if (!/^\d{1,5}$/.test(value)) return { ok: false, message: `The ${what} must be a whole number.` };
  const number = Number(value);
  if (number < min || number > max) return { ok: false, message: `The ${what} must be from ${min} to ${max}.` };
  return { ok: true, value: number };
}

export const parseSetsInput = (text: string) => parseWholeNumber(text, "sets", 1, MAX_SETS, true);
export const parseTargetRepsInput = (text: string) => parseWholeNumber(text, "reps", 1, MAX_REPS, true);
/** Blank = no target weight (null). A weight is kept as the digits typed, never through a float. */
export function parseTargetWeightInput(text: string): Parsed<string | null> {
  if (/^\s*\d{5,}/.test(text)) return { ok: false, message: "Weight can be at most 9999.99." };
  return parseWeightInput(text);
}
/** Blank = no rest time (null). */
export const parseRestInput = (text: string) => parseWholeNumber(text, "rest time", 0, MAX_REST_SECONDS, false);

export interface ExerciseErrors {
  sets?: string;
  reps?: string;
  weight?: string;
  rest?: string;
}

export interface DayErrors {
  name?: string;
  /** A training day needs at least one exercise. */
  exercises?: string;
  /** By row key. */
  items: Record<string, ExerciseErrors>;
}

export interface WeekErrors {
  /** By weekday; only days with a problem are present. */
  days: Record<number, DayErrors>;
  /** How many fields are wrong, for the summary. */
  count: number;
}

export type WeekValidation = { ok: true; request: ScheduleInput } | { ok: false; errors: WeekErrors };

/**
 * Checks the whole week and, when it is valid, builds the exact request body: days in weekday
 * order (rest days left out), exercises in the order shown, numbers as numbers and weights as
 * exact decimal strings. A training day with no exercises is refused here as incomplete
 * (the backend would accept it, but it could not be started as a workout).
 */
export function validateWeek(week: DraftWeek): WeekValidation {
  const errors: WeekErrors = { days: {}, count: 0 };
  const days: ProgrammeDayInput[] = [];

  week.forEach((day, weekday) => {
    if (day === null) return;
    const dayErrors: DayErrors = { items: {} };
    const name = parseName(day.name, "day name");
    if (!name.ok) {
      dayErrors.name = name.message;
      errors.count++;
    }
    if (day.exercises.length === 0) {
      dayErrors.exercises = "Add at least one exercise, or remove this training day.";
      errors.count++;
    }
    if (day.exercises.length > MAX_EXERCISES_PER_DAY) {
      dayErrors.exercises = `A day can hold at most ${MAX_EXERCISES_PER_DAY} exercises.`;
      errors.count++;
    }

    const exercises: PlannedExerciseInput[] = [];
    for (const row of day.exercises) {
      const rowErrors: ExerciseErrors = {};
      const sets = parseSetsInput(row.sets);
      const reps = parseTargetRepsInput(row.reps);
      const weight = parseTargetWeightInput(row.weight);
      const rest = parseRestInput(row.rest);
      if (!sets.ok) rowErrors.sets = sets.message;
      if (!reps.ok) rowErrors.reps = reps.message;
      if (!weight.ok) rowErrors.weight = weight.message;
      if (!rest.ok) rowErrors.rest = rest.message;
      if (sets.ok && reps.ok && weight.ok && rest.ok) {
        exercises.push({
          exercise_id: row.exerciseId,
          target_sets: sets.value,
          target_reps: reps.value,
          target_weight: weight.value,
          rest_seconds: rest.value,
        });
      } else {
        dayErrors.items[row.key] = rowErrors;
        errors.count += Object.keys(rowErrors).length;
      }
    }

    if (dayErrors.name || dayErrors.exercises || Object.keys(dayErrors.items).length > 0) {
      errors.days[weekday] = dayErrors;
    } else if (name.ok) {
      days.push({ day_of_week: weekday, name: name.value, exercises });
    }
  });

  return errors.count > 0 ? { ok: false, errors } : { ok: true, request: { days } };
}

// --- element ids (so the first problem can be focused) ----------------------------------------------------

export const dayNameId = (weekday: number) => `day-${weekday}-name`;
export const addExerciseId = (weekday: number) => `day-${weekday}-add`;
export const exerciseFieldId = (key: string, field: ExerciseField) => `${key}-${field}`;
export const moveButtonId = (key: string, direction: -1 | 1) => `${key}-${direction === -1 ? "up" : "down"}`;

/** The id of the first control with a problem, in reading order, or null when there is none. */
export function firstInvalidId(week: DraftWeek, errors: WeekErrors): string | null {
  for (let weekday = 0; weekday < week.length; weekday++) {
    const dayErrors = errors.days[weekday];
    const day = week[weekday];
    if (!dayErrors || !day) continue;
    if (dayErrors.name) return dayNameId(weekday);
    for (const row of day.exercises) {
      const rowErrors = dayErrors.items[row.key];
      if (!rowErrors) continue;
      for (const field of ["sets", "reps", "weight", "rest"] as const) {
        if (rowErrors[field]) return exerciseFieldId(row.key, field);
      }
    }
    if (dayErrors.exercises) return addExerciseId(weekday);
  }
  return null;
}
