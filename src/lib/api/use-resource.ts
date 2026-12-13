"use client";

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { useAuth } from "../auth/auth-context.ts";
import { createResourceStore } from "./resource-store.ts";
import type { ResourceState } from "./resource-store.ts";

export type { ResourceState } from "./resource-store.ts";

export type ApiResource<T> = ResourceState<T> & {
  /** Runs the request again, showing the loading state meanwhile. */
  retry: () => void;
};

/**
 * Loads data in the browser (the session cookie is not visible to the server, so this
 * cannot happen in a Server Component) and keeps the request tidy: it is cancelled on
 * unmount, and only the newest request can set the result.
 *
 * `load` must be STABLE: a module-level function, or wrapped in useCallback over the values
 * it uses. A new function means a new request, and the previous one is cancelled.
 *
 *   const load = useCallback((signal) => getWorkoutFrequency({ granularity }, { signal }), [granularity]);
 *   const resource = useApiResource(load);
 *
 * A 401 re-checks the session through the auth context. If the session is gone, AuthGuard
 * redirects to /login; otherwise the error state stays with a manual retry.
 */
export function useApiResource<T>(load: (signal: AbortSignal) => Promise<T>): ApiResource<T> {
  const { refreshAuth } = useAuth();
  // refreshAuth only changes when the session state does, and then AuthGuard has already
  // swapped the page out, so the store (and its request) is not recreated mid-flight.
  const store = useMemo(() => createResourceStore(load, refreshAuth), [load, refreshAuth]);
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot);

  useEffect(() => {
    store.start();
    return () => store.stop();
  }, [store]);

  return useMemo(() => ({ ...state, retry: store.retry }), [state, store]);
}
