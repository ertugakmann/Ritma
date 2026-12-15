import { ApiError } from "./client.ts";

/**
 * What a browser-side request is doing. There is never stale data: a retry or reload goes
 * back to `loading`.
 */
export type ResourceState<T> =
  | { status: "loading" }
  | { status: "success"; data: T }
  | { status: "error"; error: unknown };

/**
 * One request and its result, with no React in it so it can be tested directly
 * (useApiResource connects it with useSyncExternalStore, like the auth store).
 *
 *   loading --ok--> success        loading --failure--> error
 *   error --retry()--> loading     (a retry replaces whatever was running)
 *
 * Only the newest request may change the state, and stop() makes every request stale and
 * cancels the one in flight.
 */
export interface ResourceStore<T> {
  subscribe(listener: () => void): () => void;
  getSnapshot(): ResourceState<T>;
  getServerSnapshot(): ResourceState<T>;
  /** Called on mount: runs the request unless one is running or has finished. After a stop() it
   *  starts over from `loading`, so a screen that returns to view never shows old data. */
  start(): void;
  /** Called on unmount: cancels the request in flight and ignores its result. */
  stop(): void;
  /** Runs the request again from `loading`. Does nothing after stop(). */
  retry(): void;
}

const LOADING: ResourceState<never> = { status: "loading" };

/** Only a 401 means "the session may be gone". 403, 404, 422, 5xx and outages do not. */
export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "http" && error.status === 401;
}

export function createResourceStore<T>(
  load: (signal: AbortSignal) => Promise<T>,
  /**
   * Called once for each request answered with 401, while that request is still current.
   * Meant to re-check the session (AuthProvider's refreshAuth): if it is really gone,
   * the auth guard redirects. The request is never retried automatically.
   */
  onUnauthorized: () => unknown,
): ResourceStore<T> {
  let state: ResourceState<T> = LOADING;
  const listeners = new Set<() => void>();
  let latest = 0; // only the newest request may change the state
  let inFlight: AbortController | null = null;
  let stopped = false;

  function setState(next: ResourceState<T>): void {
    state = next;
    listeners.forEach((listener) => listener());
  }

  function cancel(): void {
    latest++;
    inFlight?.abort();
    inFlight = null;
  }

  async function run(): Promise<void> {
    cancel(); // an older answer must never overwrite a newer request
    const request = latest;
    const controller = new AbortController();
    inFlight = controller;
    try {
      const data = await load(controller.signal);
      if (request === latest) setState({ status: "success", data });
    } catch (error) {
      // Superseded, stopped or cancelled: not a failure to report.
      if (request !== latest || controller.signal.aborted) return;
      setState({ status: "error", error });
      if (isUnauthorized(error)) {
        try {
          await onUnauthorized();
        } catch {
          // The session check reports its own failures; the error state already shows.
        }
      }
    } finally {
      if (request === latest) inFlight = null;
    }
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
    start() {
      // The screen came back after stop(): a page the router kept alive while it was hidden (or a
      // Strict Mode remount) must not show what it loaded before, so it reads again from `loading`.
      if (stopped && state.status !== "loading") setState(LOADING);
      stopped = false;
      // Strict Mode runs mount -> unmount -> mount: stop() cancelled the first request.
      if (state.status === "loading" && inFlight === null) void run();
    },
    stop() {
      stopped = true;
      cancel();
    },
    retry() {
      if (stopped) return;
      if (state.status !== "loading") setState(LOADING);
      void run();
    },
  };
}
