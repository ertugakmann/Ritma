import type { ExerciseListParams, ExerciseResponse } from "../../types/workouts.ts";
import { get } from "./query.ts";
import type { ReadOptions } from "./query.ts";

/** The longest search the backend accepts once cleaned (MAX_NAME_LENGTH), in characters. */
export const MAX_SEARCH_LENGTH = 100;

/**
 * GET /exercises: the shared exercises and the user's own, sorted by name. The only query
 * parameter the backend supports is `q`, a case-insensitive "contains" search. There is no
 * limit or paging: the whole list comes back.
 *
 * `q` is trimmed, and a blank one is left out. One longer than 100 characters throws a
 * RangeError before any request is sent (the backend would answer 422).
 */
export function listExercises(params: ExerciseListParams = {}, options: ReadOptions = {}) {
  const q = params.q?.trim();
  // Counted in code points, like the backend's len(), so an emoji is one character.
  if (q !== undefined && [...q].length > MAX_SEARCH_LENGTH) {
    throw new RangeError(`q must be at most ${MAX_SEARCH_LENGTH} characters`);
  }
  return get<ExerciseResponse[]>("/exercises", { q: q || undefined }, options);
}
