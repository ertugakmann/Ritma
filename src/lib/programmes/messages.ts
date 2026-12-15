import { ApiError } from "../api/client.ts";
import { describeLoadError } from "../api/load-error-message.ts";

export type ProgrammeAction = "create" | "rename" | "activate" | "archive" | "delete" | "save-schedule";

/**
 * What a failed programme action means for the screen. Wording is fixed here; the backend's text
 * is never shown (it is only read to tell two kinds of 409 apart).
 */
export interface ProgrammeFailure {
  message: string;
  /** What is on screen may be out of date (status changed elsewhere, programme gone): re-read it. */
  resync: boolean;
  /** The session may be gone: the caller re-checks it. */
  unauthorized: boolean;
  /** For a 422: the request field the backend objected to first ("name", "exercise_id", ...). */
  field: string | null;
}

const failure = (message: string, resync = false, unauthorized = false, field: string | null = null): ProgrammeFailure => ({
  message,
  resync,
  unauthorized,
  field,
});

function conflict(action: ProgrammeAction, detail: string): ProgrammeFailure {
  switch (action) {
    case "activate":
      return /another programme/i.test(detail)
        ? failure("Another programme is already active. Archive it first, then activate this one.", true)
        : failure("This programme has been archived, so it can no longer be activated.", true);
    case "archive":
      return failure("Only an active programme can be archived. This programme's status has changed.", true);
    case "delete":
      return failure("An active programme can't be deleted. Archive it first.", true);
    case "save-schedule":
      return failure("This programme has been archived, so its schedule can no longer be edited. Your changes were not saved.", true);
    default:
      return failure("That conflicts with the programme's current state. Please reload and try again.", true);
  }
}

function invalid(action: ProgrammeAction, field: string): ProgrammeFailure {
  const named = (message: string) => failure(message, false, false, field || null);
  if (field === "exercise_id") {
    return named("One of the exercises is no longer available. Remove it and choose another.");
  }
  if (field === "name") {
    return action === "save-schedule"
      ? named("A day name is not valid. Use 1 to 100 characters.")
      : named("That name is not valid. Use 1 to 100 characters.");
  }
  if (action === "save-schedule") {
    return named("The schedule was not accepted. Check the sets, reps, weight and rest values and try again.");
  }
  return named("Some of that was not valid. Please check it and try again.");
}

export function describeProgrammeError(action: ProgrammeAction, error: unknown): ProgrammeFailure {
  if (error instanceof ApiError && error.kind === "http") {
    switch (error.status) {
      case 401:
        return failure("We could not confirm your session. Please sign in again.", false, true);
      case 404:
        return failure("This programme no longer exists.", true);
      case 409:
        return conflict(action, error.detail ?? "");
      case 422:
        return invalid(action, error.fieldErrors[0]?.field ?? "");
    }
  }
  if (error instanceof ApiError) return failure(describeLoadError(error));
  return failure("Something went wrong. Please try again.");
}

/** True for the 404 that means "this programme does not exist (any more)". */
export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "http" && error.status === 404;
}
