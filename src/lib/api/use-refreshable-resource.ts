"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useApiResource } from "./use-resource.ts";
import type { ApiResource } from "./use-resource.ts";

export type RefreshableResource<T> = ApiResource<T> & {
  /**
   * Reads the data again WITHOUT going back to the loading state, so what is on screen (an open
   * dialog, an error message, a half-edited form) stays put. If the new read fails, it falls back
   * to a normal retry, which shows the error with its retry button.
   */
  refresh: () => Promise<void>;
};

/** useApiResource plus a quiet `refresh()` for after a change. `load` must be stable, as there. */
export function useRefreshableResource<T>(load: (signal: AbortSignal) => Promise<T>): RefreshableResource<T> {
  const resource = useApiResource(load);
  // Tied to the data it was read after: a new load (another id, or the screen coming back to view)
  // produces new data, and then this older override is ignored.
  const [fresh, setFresh] = useState<{ base: T | undefined; data: T } | null>(null);
  const latest = useRef(0);
  const base = useRef<T | undefined>(undefined);
  useEffect(() => {
    base.current = resource.status === "success" ? resource.data : undefined;
  }, [resource]);
  const { retry: baseRetry } = resource;

  const retry = useCallback(() => {
    latest.current++;
    setFresh(null);
    baseRetry();
  }, [baseRetry]);

  const refresh = useCallback(async () => {
    const request = ++latest.current;
    try {
      const data = await load(new AbortController().signal);
      if (request === latest.current) setFresh({ base: base.current, data });
    } catch {
      if (request === latest.current) retry();
    }
  }, [load, retry]);

  if (fresh !== null && resource.status === "success" && fresh.base === resource.data) {
    return { status: "success", data: fresh.data, retry, refresh };
  }
  return { ...resource, retry, refresh };
}
