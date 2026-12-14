import type { WorkoutSessionResponse } from "../../types/workouts.ts";
import { describeMutationError, isAlreadyActive } from "./messages.ts";
import type { MutationFailure } from "./messages.ts";

export type StartResult =
  | { kind: "started"; session: WorkoutSessionResponse }
  /** A session was already active (409): open it instead of creating another. */
  | { kind: "resume" }
  | { kind: "failed"; failure: MutationFailure };

/**
 * Starts a workout from a programme day (or a manual one when `programmeDayId` is null). The
 * backend allows one active session per user, so a 409 means one already exists: that is a
 * resume, not an error. Any other failure is reported and nothing is assumed to have started.
 */
export async function startWorkout(
  start: (programmeDayId: number | null) => Promise<WorkoutSessionResponse>,
  programmeDayId: number | null,
): Promise<StartResult> {
  try {
    return { kind: "started", session: await start(programmeDayId) };
  } catch (error) {
    if (isAlreadyActive(error)) return { kind: "resume" };
    return { kind: "failed", failure: describeMutationError(error) };
  }
}
