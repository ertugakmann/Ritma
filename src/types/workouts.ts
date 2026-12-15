/**
 * Response shapes of the exercise, programme and workout-session endpoints, copied from the
 * backend's Pydantic schemas (backend/app/schemas/exercise.py, programme.py and workout.py).
 * The names are the backend's, so they can be found there.
 *
 * - Ids are positive integers.
 * - `day_of_week` is 0-6 with 0 = Monday. A weekday missing from a programme's `days` is a rest day.
 * - Weights are two-decimal STRINGS such as "62.50" (parse with lib/api/decimal.ts); null = not set.
 * - Dates are "YYYY-MM-DD" in the user's timezone; datetimes are ISO 8601 with a UTC offset.
 */
import type { DecimalString, IsoDate } from "./analytics.ts";

/** An ISO 8601 datetime with a timezone designator, e.g. "2026-12-13T09:30:00.123456Z". */
export type IsoDateTime = string;

// --- exercises (GET /exercises) ---------------------------------------------------------------

export interface ExerciseResponse {
  id: number;
  name: string;
  muscle_group: string | null;
  equipment: string | null;
  /** True for the built-in exercises shared by everyone; false for the user's own. */
  is_shared: boolean;
}

// --- programmes (GET /programmes, GET /programmes/{id}) ----------------------------------------

export type ProgrammeStatus = "draft" | "active" | "archived";

/** What the list endpoint returns: no schedule. */
export interface ProgrammeResponse {
  id: number;
  name: string;
  status: ProgrammeStatus;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface PlannedExerciseResponse {
  id: number;
  /** Order within the day, assigned by the server. */
  position: number;
  exercise: ExerciseResponse;
  target_sets: number;
  /** A single number, not a range. */
  target_reps: number;
  target_weight: DecimalString | null;
  rest_seconds: number | null;
}

export interface ProgrammeDayResponse {
  id: number;
  /** 0 = Monday ... 6 = Sunday. */
  day_of_week: number;
  name: string;
  /** In stored (position) order. */
  exercises: PlannedExerciseResponse[];
}

/** A programme with its weekly schedule; `days` come in weekday order. */
export interface ProgrammeDetailResponse extends ProgrammeResponse {
  days: ProgrammeDayResponse[];
}

// --- workout sessions (GET /workout-sessions...) -----------------------------------------------

export type SessionStatus = "in_progress" | "completed" | "abandoned";

export interface WorkoutSetResponse {
  /** 1-based, numbered by the server. */
  set_number: number;
  reps: number;
  weight: DecimalString | null;
}

export interface SessionExerciseResponse {
  id: number;
  position: number;
  /** Null when the exercise was deleted after the session; `name` is the snapshot taken then. */
  exercise_id: number | null;
  name: string;
  completed: boolean;
  /** Targets copied from the programme when started from a programme day; otherwise null. */
  target_sets: number | null;
  target_reps: number | null;
  target_weight: DecimalString | null;
  sets: WorkoutSetResponse[];
}

/** One session with its exercises and sets (GET /workout-sessions/{id} and /current). */
export interface WorkoutSessionResponse {
  id: number;
  status: SessionStatus;
  /** The programme day's name when started from one; null for a manual session. */
  title: string | null;
  started_at: IsoDateTime;
  completed_at: IsoDateTime | null;
  /** The user's calendar date when the session started. */
  local_date: IsoDate;
  duration_seconds: number;
  programme_id: number | null;
  programme_day_id: number | null;
  exercises: SessionExerciseResponse[];
}

/** One row of the history list: counts only, no exercises or sets. */
export interface WorkoutSessionSummaryResponse {
  id: number;
  status: SessionStatus;
  title: string | null;
  local_date: IsoDate;
  started_at: IsoDateTime;
  completed_at: IsoDateTime | null;
  duration_seconds: number;
  exercise_count: number;
  completed_exercise_count: number;
  set_count: number;
}

/** Newest first. Both cursor fields are null on the last page, and set together otherwise. */
export interface SessionHistoryResponse {
  items: WorkoutSessionSummaryResponse[];
  next_before_started_at: IsoDateTime | null;
  next_before_id: number | null;
}

// --- query parameters --------------------------------------------------------------------------

export interface ExerciseListParams {
  /** Case-insensitive "contains" search on the name. Blank means no filter. */
  q?: string;
}

/** Where the next history page starts: copy both from the previous page's `next_before_*`. */
export interface SessionHistoryCursor {
  startedAt: IsoDateTime;
  id: number;
}

export interface SessionHistoryParams {
  /** 1-100 (backend default 20). */
  limit?: number;
  before?: SessionHistoryCursor;
  /** Only sessions with this status. Omit for every status. Keep it the same on every page of one listing. */
  status?: SessionStatus;
}

// --- request body of PUT /programmes/{id}/schedule ------------------------------------------------
// The whole week is replaced at once. The backend refuses any other field (ids, positions, status)
// with a 422; an exercise's position is its index in `exercises`.

export interface PlannedExerciseInput {
  /** A shared exercise or one of the user's own. */
  exercise_id: number;
  /** Whole number, 1-20. */
  target_sets: number;
  /** Whole number, 1-100 (a single target, not a range). */
  target_reps: number;
  /** A decimal STRING in kg (at most 2 decimals, 0 to 9999.99) so it is exact, or null for none. */
  target_weight: DecimalString | null;
  /** Whole seconds, 0-3600, or null for none. */
  rest_seconds: number | null;
}

export interface ProgrammeDayInput {
  /** 0 = Monday ... 6 = Sunday; each weekday at most once. */
  day_of_week: number;
  /** 1-100 characters. */
  name: string;
  /** At most 30. */
  exercises: PlannedExerciseInput[];
}

/** At most 7 days. A weekday that is left out is a rest day; `{ days: [] }` clears the schedule. */
export interface ScheduleInput {
  days: ProgrammeDayInput[];
}

// --- request bodies for the session mutations ----------------------------------------------------
// (POST/PATCH/PUT bodies of /workout-sessions; the backend refuses any other field with a 422)

/** One logged set as sent in PUT .../sets. `weight` is a decimal STRING (at most 2 decimals,
 *  0 to 9999.99) so it is exact, or null for bodyweight / not recorded. `reps` is 0-100 (0 = a
 *  failed attempt). */
export interface SessionSetInput {
  reps: number;
  weight: DecimalString | null;
}
