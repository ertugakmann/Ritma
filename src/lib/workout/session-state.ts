import type { SessionExerciseResponse, WorkoutSessionResponse } from "../../types/workouts.ts";

/**
 * Pure updates of the session held on screen. They are applied only with a server answer, never
 * with what was merely sent, so the screen never shows something the backend did not confirm.
 */

/** Entries in position order (ties keep their given order). */
export function sortedExercises(exercises: readonly SessionExerciseResponse[]): SessionExerciseResponse[] {
  return exercises
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => a.entry.position - b.entry.position || a.index - b.index)
    .map(({ entry }) => entry);
}

/** The server's new version of one entry; the rest are untouched. Unknown id: unchanged. */
export function withEntryReplaced(session: WorkoutSessionResponse, entry: SessionExerciseResponse): WorkoutSessionResponse {
  return { ...session, exercises: session.exercises.map((e) => (e.id === entry.id ? entry : e)) };
}

/** A newly added entry, at the end. Adding an id already present replaces it instead (never a duplicate row). */
export function withEntryAdded(session: WorkoutSessionResponse, entry: SessionExerciseResponse): WorkoutSessionResponse {
  if (session.exercises.some((e) => e.id === entry.id)) return withEntryReplaced(session, entry);
  return { ...session, exercises: sortedExercises([...session.exercises, entry]) };
}

/** After a delete: the entry is gone and the rest are numbered 0..n-1 in order, as the server does. */
export function withEntryRemoved(session: WorkoutSessionResponse, entryId: number): WorkoutSessionResponse {
  const rest = sortedExercises(session.exercises).filter((e) => e.id !== entryId);
  return { ...session, exercises: rest.map((e, position) => ({ ...e, position })) };
}

export function countSets(session: Pick<WorkoutSessionResponse, "exercises">): number {
  return session.exercises.reduce((sum, e) => sum + e.sets.length, 0);
}

export function countCompletedExercises(session: Pick<WorkoutSessionResponse, "exercises">): number {
  return session.exercises.filter((e) => e.completed).length;
}

/**
 * The elapsed time to show: the server's `duration_seconds` when the session was fetched, plus
 * the time that has passed on this device since (a difference of two readings of the same
 * clock, so neither timezone nor clock offset matters). Never negative.
 */
export function elapsedSeconds(serverSeconds: number, fetchedAtMs: number, nowMs: number): number {
  return Math.max(0, Math.floor(serverSeconds + (nowMs - fetchedAtMs) / 1000));
}

/** 75 -> "1:15", 3725 -> "1:02:05". */
export function formatClock(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  const two = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}
