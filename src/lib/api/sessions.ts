import type {
  SessionHistoryParams,
  SessionHistoryResponse,
  WorkoutSessionResponse,
} from "../../types/workouts.ts";
import { MAX_ID, MAX_LIMIT, checkInt, get } from "./query.ts";
import type { ReadOptions } from "./query.ts";

/** A datetime with a timezone designator (Z or +hh:mm), which the backend requires for cursors. */
const AWARE_DATETIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;

/** GET /workout-sessions/current: the in-progress session, or null when there is none. */
export function getCurrentSession(options: ReadOptions = {}) {
  return get<WorkoutSessionResponse | null>("/workout-sessions/current", {}, options);
}

/** GET /workout-sessions/{id}: one session with its exercises and sets. 404 if missing or not the user's. */
export function getSession(sessionId: number, options: ReadOptions = {}) {
  checkInt("sessionId", sessionId, 1, MAX_ID);
  return get<WorkoutSessionResponse>(`/workout-sessions/${sessionId}`, {}, options);
}

/**
 * GET /workout-sessions: sessions of every status, newest first, one page at a time. To get the
 * next page pass `before` built from the previous page's `next_before_started_at` and
 * `next_before_id`; the backend needs both together, which the type enforces.
 */
export function getSessionHistory(params: SessionHistoryParams = {}, options: ReadOptions = {}) {
  checkInt("limit", params.limit, 1, MAX_LIMIT);
  const { before } = params;
  if (before) {
    checkInt("before.id", before.id, 1, MAX_ID);
    if (!AWARE_DATETIME.test(before.startedAt)) {
      throw new RangeError(`before.startedAt must be an ISO datetime with a timezone: ${before.startedAt}`);
    }
  }
  return get<SessionHistoryResponse>(
    "/workout-sessions",
    { limit: params.limit, before_started_at: before?.startedAt, before_id: before?.id },
    options,
  );
}
