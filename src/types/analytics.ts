/**
 * Response shapes of the analytics and progress endpoints, copied from the backend's
 * Pydantic schemas (backend/app/schemas/analytics.py and progress.py).
 *
 * - Dates are "YYYY-MM-DD" strings in the user's timezone.
 * - Weights and volumes are two-decimal STRINGS such as "80.00" (never numbers); parse them
 *   with parseDecimal / parseNullableDecimal from lib/api/decimal.ts.
 * - Ids are positive integers; `exercise_id` is null for history of a deleted exercise.
 * - Field names are the wire names (snake_case), including the `from` / `to` range keys.
 */

/** "YYYY-MM-DD" */
export type IsoDate = string;
/** A two-decimal number as sent by the API, e.g. "80.00". */
export type DecimalString = string;

export type Granularity = "week" | "month";

// --- GET /analytics/streak ---------------------------------------------------

export interface StreakResponse {
  current_streak: number;
  longest_streak: number;
  /** First day of the current streak. */
  streak_start_date: IsoDate | null;
  /** Most recent planned day that was done. */
  last_workout_date: IsoDate | null;
  /** Null when the user has never had an active programme. */
  tracking_since: IsoDate | null;
}

// --- GET /progress/summary ---------------------------------------------------

export interface ProgressSummaryResponse {
  total_completed_sessions: number;
  total_training_seconds: number;
  /** Null when there are no completed sessions. */
  average_duration_seconds: number | null;
  last_session_date: IsoDate | null;
  exercises_with_records: number;
}

// --- GET /progress/personal-records ------------------------------------------

export interface WeightRecord {
  weight: DecimalString;
  reps: number;
  date: IsoDate;
}

/** Most reps in a set with no positive weight recorded (bodyweight OR not recorded). */
export interface BodyweightRecord {
  reps: number;
  date: IsoDate;
}

export interface OneRepMax {
  value: DecimalString;
  source_weight: DecimalString;
  source_reps: number;
  date: IsoDate;
  /** False when the source set was a single rep; true when calculated (Epley, 2–12 reps). */
  estimated: boolean;
}

export interface PersonalRecordItem {
  exercise_id: number | null;
  exercise_name: string;
  heaviest_weight: WeightRecord | null;
  best_reps_at_weight: WeightRecord | null;
  bodyweight_best_reps: BodyweightRecord | null;
  estimated_1rm: OneRepMax | null;
}

export interface PersonalRecordsResponse {
  items: PersonalRecordItem[];
}

// --- GET /progress/exercises/{exercise_id} -----------------------------------

export interface ProgressPoint {
  date: IsoDate;
  session_id: number;
  /** Heaviest positive weight with successful reps; null when the session had none. */
  top_weight: DecimalString | null;
  best_reps: number;
  total_sets: number;
  /** Null when the session had no weighted sets. */
  volume_kg: DecimalString | null;
  estimated_1rm: OneRepMax | null;
}

export interface ExerciseProgressResponse {
  exercise_id: number;
  exercise_name: string;
  from: IsoDate;
  to: IsoDate;
  points: ProgressPoint[];
}

// --- GET /analytics/workout-frequency ----------------------------------------

export interface FrequencyBucket {
  /** Monday of the week, or the first day of the month. */
  period_start: IsoDate;
  sessions: number;
  training_seconds: number;
}

export interface WorkoutFrequencyResponse {
  granularity: Granularity;
  from: IsoDate;
  to: IsoDate;
  buckets: FrequencyBucket[];
}

// --- GET /analytics/training-volume ------------------------------------------

export interface VolumeBucket {
  period_start: IsoDate;
  volume_kg: DecimalString;
  weighted_sets: number;
}

export interface TrainingVolumeResponse {
  granularity: Granularity;
  from: IsoDate;
  to: IsoDate;
  total_volume_kg: DecimalString;
  buckets: VolumeBucket[];
}

// --- GET /analytics/training-volume/exercises --------------------------------

export interface ExerciseVolume {
  exercise_id: number | null;
  exercise_name: string;
  volume_kg: DecimalString;
  weighted_sets: number;
}

export interface ExerciseVolumeResponse {
  from: IsoDate;
  to: IsoDate;
  /** Covers every exercise in the range, not only the `limit` listed. */
  total_volume_kg: DecimalString;
  items: ExerciseVolume[];
}

// --- Query parameters --------------------------------------------------------

/** Optional date range. Without it the backend applies its own defaults. */
export interface DateRangeParams {
  from?: IsoDate;
  to?: IsoDate;
}

export interface PersonalRecordsParams {
  /** 1–100 (backend default 50). */
  limit?: number;
  /** A live exercise id: only that exercise is returned (404 if it is not the user's). */
  exerciseId?: number;
}

/** Ranges are whole periods; the backend allows at most 120 of them and defaults to 12. */
export interface PeriodParams extends DateRangeParams {
  /** Backend default "week". */
  granularity?: Granularity;
}

export interface ExerciseVolumeParams extends DateRangeParams {
  /** 1–100 (backend default 20). */
  limit?: number;
}
