import { ApiError } from "./client.ts";
import { ApiConfigError } from "./config.ts";

/**
 * A fixed, safe sentence for something that failed to load. Backend wording and technical
 * details are never copied into it.
 */
export function describeLoadError(error: unknown): string {
  if (error instanceof ApiConfigError) {
    return "This app is not set up to reach the server. Please contact support.";
  }
  if (error instanceof ApiError) {
    if (error.kind === "network") {
      return error.timedOut
        ? "The server took too long to respond. Please try again."
        : "We could not reach Ritma. Check your connection and try again.";
    }
    if (error.kind === "invalid-response") {
      return "Ritma sent an unexpected response. Please try again in a moment.";
    }
    switch (error.status) {
      case 401:
        return "We could not confirm your session. Please try again.";
      case 403:
        return "You do not have access to this.";
      case 404:
        return "We could not find this.";
      case 429:
        return "Too many requests. Please wait a moment and try again.";
      case 422:
        return "This request was not valid. Please try again.";
      default:
        return "Ritma is having trouble right now. Please try again in a moment.";
    }
  }
  return "Something went wrong while loading this. Please try again.";
}
