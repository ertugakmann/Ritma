import type { AuthErrorReason, AuthState, User } from "../../types/auth.ts";
import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";

/**
 * The session state machine, with no React in it so it can be tested directly.
 * AuthProvider connects it to React with useSyncExternalStore.
 *
 *   loading --/auth/me ok--> authenticated
 *   loading --401----------> unauthenticated
 *   loading --anything else> error
 * and refresh() can move any state to any of the three results. It never goes back to
 * `loading`, and a failed refresh never keeps the previous user.
 *
 *   any --logout ok-----> unauthenticated   (no /auth/me needed: the backend said so)
 *   any --logout failed-> unchanged         (an outage never signs anyone out locally)
 */
export interface AuthStore {
  subscribe(listener: () => void): () => void;
  getSnapshot(): AuthState;
  getServerSnapshot(): AuthState;
  /** Re-checks the session. Resolves with the state once this call (or a newer one) settles. */
  refresh(): Promise<AuthState>;
  /** Called on mount: runs the first check unless one has already finished or is running. */
  start(): void;
  /** Called on unmount: cancels the request in flight and ignores its result. */
  stop(): void;
  /**
   * Sends the logout request. Once it succeeds the state becomes `unauthenticated` and any
   * session check still running is cancelled, since its answer predates the logout.
   * If it fails, the state is left as it was and the promise rejects with the error.
   * While one logout is running, further calls share it instead of sending another.
   */
  logout(send: () => Promise<unknown>): Promise<void>;
}

const LOADING: AuthState = { status: "loading" };
const UNAUTHENTICATED: AuthState = { status: "unauthenticated" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Keeps only the three safe fields, and only if they have the right types. */
function parseUser(value: unknown): User | null {
  if (!isRecord(value)) return null;
  const { id, email, timezone } = value;
  if (typeof id !== "number" || typeof email !== "string" || typeof timezone !== "string") {
    return null;
  }
  return { id, email, timezone };
}

function errorState(reason: AuthErrorReason): AuthState {
  return { status: "error", reason };
}

function stateFromError(error: unknown): AuthState {
  if (error instanceof ApiError) {
    if (error.kind === "network") return errorState("network");
    if (error.kind === "invalid-response") return errorState("invalid-response");
    return error.status === 401 ? UNAUTHENTICATED : errorState("server");
  }
  if (error instanceof ApiConfigError) return errorState("configuration");
  return errorState("unexpected");
}

function sameState(a: AuthState, b: AuthState): boolean {
  if (a.status !== b.status) return false;
  if (a.status === "authenticated" && b.status === "authenticated") {
    return a.user.id === b.user.id && a.user.email === b.user.email && a.user.timezone === b.user.timezone;
  }
  if (a.status === "error" && b.status === "error") return a.reason === b.reason;
  return true;
}

export function createAuthStore(fetchUser: (signal: AbortSignal) => Promise<unknown>): AuthStore {
  let state: AuthState = LOADING;
  const listeners = new Set<() => void>();
  let latestRequest = 0; // only the newest request may change the state
  let inFlight: AbortController | null = null;
  let newest: Promise<AuthState> | null = null; // the promise of the latest request
  let stopped = false;
  let loggingOut: Promise<void> | null = null; // the logout request in flight, if any

  function setState(next: AuthState): void {
    if (sameState(state, next)) return; // same result: keep the object, skip re-renders
    state = next;
    listeners.forEach((listener) => listener());
  }

  async function run(request: number, controller: AbortController): Promise<AuthState> {
    try {
      const user = parseUser(await fetchUser(controller.signal));
      if (request === latestRequest) setState(user ? { status: "authenticated", user } : errorState("invalid-response"));
    } catch (error) {
      if (request === latestRequest) setState(stateFromError(error));
    } finally {
      if (request === latestRequest) inFlight = null;
    }
    // A call that was superseded reports the outcome of the newest request, not a stale one.
    return request === latestRequest ? state : (newest ?? state);
  }

  /** Makes every session check still running stale, and cancels its request. */
  function cancelChecks(): void {
    latestRequest++;
    newest = null;
    inFlight?.abort();
    inFlight = null;
  }

  async function sendLogout(send: () => Promise<unknown>): Promise<void> {
    await send(); // rejects unless the backend confirmed it, leaving the state untouched
    cancelChecks();
    setState(UNAUTHENTICATED);
  }

  function refresh(): Promise<AuthState> {
    if (stopped) return Promise.resolve(state);
    inFlight?.abort(); // an older answer could predate a login/logout, so it must not win
    const request = ++latestRequest;
    const controller = new AbortController();
    inFlight = controller;
    newest = run(request, controller);
    return newest;
  }

  return {
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    getSnapshot: () => state,
    getServerSnapshot: () => LOADING,
    refresh,
    start() {
      stopped = false;
      if (state.status === "loading" && inFlight === null) void refresh();
    },
    stop() {
      stopped = true;
      cancelChecks();
    },
    logout(send) {
      // .finally() always runs after this assignment, even if send() throws synchronously.
      loggingOut ??= sendLogout(send).finally(() => {
        loggingOut = null;
      });
      return loggingOut;
    },
  };
}
