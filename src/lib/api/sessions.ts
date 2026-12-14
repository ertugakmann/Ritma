import type {
  SessionExerciseResponse,
  SessionHistoryParams,
  SessionHistoryResponse,
  SessionSetInput,
  SessionStatus,
  WorkoutSessionResponse,
} from "../../types/workouts.ts";
import { apiRequest } from "./client.ts";
import { MAX_ID, MAX_LIMIT, checkInt, get } from "./query.ts";
import type { ReadOptions } from "./query.ts";

/** A datetime with a timezone designator (Z or +hh:mm), which the backend requires for cursors. */
const AWARE_DATETIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;

/** GET /workout-sessions/current: the in-progress session, or null when there is none. */
export function getCurrentSession(options: ReadOptions = {}) {
  return get<WorkoutSessionResponse | null>("/workout-sessions/current", {}, options);
}

const SESSION_STATUSES: readonly SessionStatus[] = ["in_progress", "completed", "abandoned"];

/** GET /workout-sessions/{id}: one session with its exercises and sets. 404 if missing or not the user's. */
export function getSession(sessionId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  return get<WorkoutSessionResponse>(`/workout-sessions/${sessionId}`, {}, options);
}

/**
 * GET /workout-sessions: sessions of every status, newest first, one page at a time. To get the
 * next page pass `before` built from the previous page's `next_before_started_at` and
 * `next_before_id`; the backend needs both together, which the type enforces. `status` keeps only
 * sessions with that status (the ordering and cursor are the same); pass the same one on every page.
 */
export function getSessionHistory(params: SessionHistoryParams = {}, options: ReadOptions = {}) {
  checkInt("limit", params.limit, 1, MAX_LIMIT);
  const { before, status } = params;
  if (status !== undefined && !SESSION_STATUSES.includes(status)) {
    throw new RangeError(`status must be one of ${SESSION_STATUSES.join(", ")}: ${status}`);
  }
  if (before) {
    checkInt("before.id", before.id, 1, MAX_ID);
    if (!AWARE_DATETIME.test(before.startedAt)) {
      throw new RangeError(`before.startedAt must be an ISO datetime with a timezone: ${before.startedAt}`);
    }
  }
  return get<SessionHistoryResponse>(
    "/workout-sessions",
    { limit: params.limit, status, before_started_at: before?.startedAt, before_id: before?.id },
    options,
  );
}

// --- mutations ---------------------------------------------------------------------------------------
//
// Every one of these changes data, so none is retried or cached here, and none may be assumed to
// have worked until it resolves: use the returned object, not what was sent. A 409 means the
// session is no longer active (or a limit was reached), a 404 that the session or entry is gone.

/** The most logged sets the backend keeps per exercise (MAX_SETS_PER_ENTRY). */
export const MAX_SETS_PER_ENTRY = 20;

/** The most exercises a session can hold (MAX_ENTRIES_PER_SESSION). */
export const MAX_ENTRIES_PER_SESSION = 50;

/** POST /workout-sessions: start a session from a programme day, or a manual one when no day is given.
 *  201 with the new session; 409 if one is already active; 422 for an unknown day. */
export function startSession(programmeDayId: number | null = null, options: ReadOptions = {}) {
  checkInt("programmeDayId", programmeDayId ?? undefined, 1, MAX_ID);
  return apiRequest<WorkoutSessionResponse>("/workout-sessions", {
    method: "POST",
    body: programmeDayId === null ? {} : { programme_day_id: programmeDayId },
    ...options,
  });
}

/** POST /workout-sessions/{id}/exercises: append an exercise (shared or the user's own). The same
 *  exercise may be added again. 201 with the new entry. */
export function addSessionExercise(sessionId: number, exerciseId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  checkInt("exerciseId", exerciseId, 1, MAX_ID);
  return apiRequest<SessionExerciseResponse>(`/workout-sessions/${sessionId}/exercises`, {
    method: "POST",
    body: { exercise_id: exerciseId },
    ...options,
  });
}

/** PATCH /workout-sessions/{id}/exercises/{entryId}: mark an entry done or not done. */
export function setSessionExerciseCompleted(
  sessionId: number,
  entryId: number,
  completed: boolean,
  options: ReadOptions = {},
) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  checkInt("entryId", entryId, 1, MAX_ID);
  if (typeof completed !== "boolean") throw new TypeError("completed must be a boolean");
  return apiRequest<SessionExerciseResponse>(`/workout-sessions/${sessionId}/exercises/${entryId}`, {
    method: "PATCH",
    body: { completed },
    ...options,
  });
}

/**
 * PUT /workout-sessions/{id}/exercises/{entryId}/sets: replaces ALL of the entry's logged sets, in
 * the order given (numbered from 1). Anything left out is deleted, so always send the complete list
 * built from the latest server answer; `[]` removes every set. More than 20 sets throws a
 * RangeError before any request is sent.
 */
export function replaceExerciseSets(
  sessionId: number,
  entryId: number,
  sets: readonly SessionSetInput[],
  options: ReadOptions = {},
) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  checkInt("entryId", entryId, 1, MAX_ID);
  if (sets.length > MAX_SETS_PER_ENTRY) throw new RangeError(`At most ${MAX_SETS_PER_ENTRY} sets per exercise`);
  return apiRequest<SessionExerciseResponse>(`/workout-sessions/${sessionId}/exercises/${entryId}/sets`, {
    method: "PUT",
    body: { sets: sets.map((set) => ({ reps: set.reps, weight: set.weight })) },
    ...options,
  });
}

/** DELETE /workout-sessions/{id}/exercises/{entryId}: removes the entry AND its sets (204). The
 *  remaining entries are renumbered by the server. */
export function removeSessionExercise(sessionId: number, entryId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  checkInt("entryId", entryId, 1, MAX_ID);
  return apiRequest<void>(`/workout-sessions/${sessionId}/exercises/${entryId}`, { method: "DELETE", ...options });
}

/** POST /workout-sessions/{id}/end: in progress -> completed. Ending a completed session again
 *  returns it unchanged; an abandoned one is a 409. */
export function endSession(sessionId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  return apiRequest<WorkoutSessionResponse>(`/workout-sessions/${sessionId}/end`, { method: "POST", ...options });
}

/** POST /workout-sessions/{id}/abandon: in progress -> abandoned (never counts as completed; sets
 *  and exercises are kept). Abandoning an abandoned session again returns it unchanged; a
 *  completed one is a 409. */
export function abandonSession(sessionId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  return apiRequest<WorkoutSessionResponse>(`/workout-sessions/${sessionId}/abandon`, { method: "POST", ...options });
}
