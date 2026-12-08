import type { AuthErrorReason } from "../../types/auth.ts";
import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";

const CANNOT_REACH = "We could not reach Ritma. Check your connection and try again.";
const CONFIGURATION = "This app is not set up to reach the server. Please contact support.";

/**
 * Shown when the session could not be checked (anything but a 401). The user is still
 * signed in as far as we know, so the wording never says otherwise.
 */
export function describeSessionError(reason: AuthErrorReason): string {
  switch (reason) {
    case "network":
      return CANNOT_REACH;
    case "server":
    case "invalid-response":
      return "Ritma is having trouble right now. Please try again in a moment.";
    case "configuration":
      return CONFIGURATION;
    default:
      return "Something went wrong while checking your session. Please try again.";
  }
}

/**
 * Turns anything a failed logout throws into a fixed, safe sentence.
 * The backend's own wording is never copied through.
 */
export function describeLogoutFailure(error: unknown): string {
  if (error instanceof ApiConfigError) return CONFIGURATION;
  // No answer (offline, or a timeout) is ambiguous: the backend may have ended the session
  // before the response was lost, so never claim either way. Retrying is safe.
  if (error instanceof ApiError && error.kind === "network") {
    return "We could not confirm that you were signed out. Check your connection and try again.";
  }
  return "We could not sign you out. Please try again.";
}
