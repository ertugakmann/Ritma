import type { AuthState } from "../../types/auth.ts";

/** What a protected route shows for each session state. */
export type GuardView =
  /** /auth/me has not answered yet: show a loading state, nothing protected. */
  | "checking"
  /** The backend said 401 (or confirmed a logout): go to /login. */
  | "redirect"
  /** The check failed for another reason: offer a retry. Never a redirect. */
  | "error"
  /** A confirmed session: render the app. */
  | "content";

export function guardView(status: AuthState["status"]): GuardView {
  switch (status) {
    case "authenticated":
      return "content";
    case "unauthenticated":
      return "redirect";
    case "error":
      return "error";
    default:
      return "checking";
  }
}
