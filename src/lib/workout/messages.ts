import { ApiError } from "../api/client.ts";
import { describeLoadError } from "../api/load-error-message.ts";
import type { SessionStatus } from "../../types/workouts.ts";

/**
 * What a failed workout action means for the screen. `resync` says the screen should re-read the
 * session from the server, because what it shows may be out of date (it ended elsewhere, or the
 * entry is gone). Wording is fixed here; the backend's text is never shown.
 */
export interface MutationFailure {
  message: string;
  resync: boolean;
  /** The session is no longer active (409/404 on a session action): stop offering changes. */
  ended: boolean;
}

export function describeMutationError(error: unknown): MutationFailure {
  if (error instanceof ApiError && error.kind === "http") {
    switch (error.status) {
      case 401:
        return { message: "We could not confirm your session. Please sign in again.", resync: false, ended: false };
      case 404:
        return { message: "That item no longer exists. The workout has been refreshed.", resync: true, ended: false };
      case 409: {
        const detail = error.detail ?? "";
        if (/at most \d+ exercises/i.test(detail)) {
          return { message: "A workout can hold at most 50 exercises.", resync: false, ended: false };
        }
        return { message: "This workout has already ended, so it can no longer be changed.", resync: true, ended: true };
      }
      case 422: {
        const field = error.fieldErrors[0]?.field ?? "";
        if (field.includes("weight")) return { message: "That weight is not valid. Use 0 to 9999.99 with at most two decimals.", resync: false, ended: false };
        if (field.includes("reps")) return { message: "Those reps are not valid. Use a whole number from 0 to 100.", resync: false, ended: false };
        if (field.includes("exercise_id")) return { message: "That exercise is no longer available.", resync: false, ended: false };
        if (field.includes("programme_day_id")) return { message: "That programme day is no longer available.", resync: false, ended: false };
        return { message: "Some of that was not valid. Please check it and try again.", resync: false, ended: false };
      }
    }
  }
  return { message: describeLoadError(error), resync: false, ended: false };
}

/** True for the 409 that POST /workout-sessions answers when a session is already active. */
export function isAlreadyActive(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "http" && error.status === 409;
}

/** The heading of the screen shown when the workout is no longer active, by how the server says it ended. */
export function endedHeading(status: SessionStatus | null): string {
  if (status === "completed") return "This workout was completed";
  if (status === "abandoned") return "This workout was abandoned";
  return "This workout has ended"; // unknown (or, oddly, still in progress): claim nothing more
}
