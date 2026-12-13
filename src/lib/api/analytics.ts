import type {
  DateRangeParams,
  ExerciseProgressResponse,
  ExerciseVolumeParams,
  ExerciseVolumeResponse,
  PeriodParams,
  PersonalRecordsParams,
  PersonalRecordsResponse,
  ProgressSummaryResponse,
  StreakResponse,
  TrainingVolumeResponse,
  WorkoutFrequencyResponse,
} from "../../types/analytics.ts";
import { apiRequest } from "./client.ts";

/**
 * Typed wrappers for the analytics and progress endpoints. Each is one GET through
 * apiRequest, so cookies, timeouts, cancellation and ApiError behave as everywhere else.
 * Pass `signal` (and optionally `timeoutMs`) through `options`.
 *
 * Parameters outside the backend's limits throw a RangeError before any request is sent.
 * Weights and volumes in the responses are strings: see decimal.ts.
 */
export interface AnalyticsRequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
}

/** Same bound as MAX_ID in the backend's schemas (PostgreSQL integer). */
const MAX_ID = 2_147_483_647;
const MAX_LIMIT = 100;
const GRANULARITIES = ["week", "month"];
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

type Query = Record<string, string | number | undefined>;

/** Encodes the defined values only; returns "" or "?a=1&b=2". */
function queryString(query: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

function checkInt(name: string, value: number | undefined, min: number, max: number): void {
  if (value === undefined) return;
  if (!Number.isInteger(value) || value < min || value > max) {
    throw new RangeError(`${name} must be an integer from ${min} to ${max}: ${value}`);
  }
}

function checkDate(name: string, value: string | undefined): void {
  if (value === undefined) return;
  // Shape only: the backend decides whether the calendar date and range are valid (422).
  if (!ISO_DATE.test(value)) throw new RangeError(`${name} must be YYYY-MM-DD: ${value}`);
}

function rangeQuery({ from, to }: DateRangeParams): Query {
  checkDate("from", from);
  checkDate("to", to);
  return { from, to };
}

function get<T>(path: string, query: Query, options: AnalyticsRequestOptions): Promise<T> {
  return apiRequest<T>(`${path}${queryString(query)}`, options);
}

export function getWorkoutStreak(options: AnalyticsRequestOptions = {}) {
  return get<StreakResponse>("/analytics/streak", {}, options);
}

export function getProgressSummary(options: AnalyticsRequestOptions = {}) {
  return get<ProgressSummaryResponse>("/progress/summary", {}, options);
}

export function getPersonalRecords(
  params: PersonalRecordsParams = {},
  options: AnalyticsRequestOptions = {},
) {
  checkInt("limit", params.limit, 1, MAX_LIMIT);
  checkInt("exerciseId", params.exerciseId, 1, MAX_ID);
  return get<PersonalRecordsResponse>(
    "/progress/personal-records",
    { limit: params.limit, exercise_id: params.exerciseId },
    options,
  );
}

export function getExerciseProgress(
  exerciseId: number,
  params: DateRangeParams = {},
  options: AnalyticsRequestOptions = {},
) {
  checkInt("exerciseId", exerciseId, 1, MAX_ID);
  return get<ExerciseProgressResponse>(`/progress/exercises/${exerciseId}`, rangeQuery(params), options);
}

function periodQuery(params: PeriodParams): Query {
  if (params.granularity !== undefined && !GRANULARITIES.includes(params.granularity)) {
    throw new RangeError(`granularity must be "week" or "month": ${params.granularity}`);
  }
  return { granularity: params.granularity, ...rangeQuery(params) };
}

export function getWorkoutFrequency(params: PeriodParams = {}, options: AnalyticsRequestOptions = {}) {
  return get<WorkoutFrequencyResponse>("/analytics/workout-frequency", periodQuery(params), options);
}

export function getTrainingVolume(params: PeriodParams = {}, options: AnalyticsRequestOptions = {}) {
  return get<TrainingVolumeResponse>("/analytics/training-volume", periodQuery(params), options);
}

export function getTrainingVolumeByExercise(
  params: ExerciseVolumeParams = {},
  options: AnalyticsRequestOptions = {},
) {
  checkInt("limit", params.limit, 1, MAX_LIMIT);
  return get<ExerciseVolumeResponse>(
    "/analytics/training-volume/exercises",
    { ...rangeQuery(params), limit: params.limit },
    options,
  );
}
