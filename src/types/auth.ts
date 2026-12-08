/** The only user fields the API returns. Never add private backend fields here. */
export interface User {
  id: number;
  email: string;
  /** IANA timezone name, e.g. "Europe/London". */
  timezone: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest extends LoginRequest {
  /** IANA timezone name, e.g. from Intl.DateTimeFormat().resolvedOptions().timeZone. */
  timezone: string;
}

/** Why session verification failed for a reason other than "not signed in". */
export type AuthErrorReason =
  | "network"
  | "server"
  | "invalid-response"
  | "configuration"
  | "unexpected";

/**
 * Where the session check stands. `unauthenticated` means the backend said 401 and
 * nothing else: outages and bad responses are `error`, never "logged out".
 */
export type AuthState =
  | { status: "loading" }
  | { status: "authenticated"; user: User }
  | { status: "unauthenticated" }
  | { status: "error"; reason: AuthErrorReason };
