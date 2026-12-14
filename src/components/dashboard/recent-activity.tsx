"use client";

import { Clock, History } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { isUnauthorized } from "@/lib/api/resource-store";
import { useApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import {
  activityAfterPage,
  activityFromFirstPage,
  describeActivity,
  describeLoaded,
  isHistoryEmpty,
  loadCompletedPage,
} from "@/lib/dashboard/recent-activity";
import type { ActivityState } from "@/lib/dashboard/recent-activity";
import { useNow } from "@/lib/use-now";
import { createLock } from "@/lib/workout/lock";
import type { SessionHistoryResponse } from "@/types/workouts";

// Module-level, so the reference never changes and the request is not repeated on re-render.
const loadFirstPage = (signal: AbortSignal) => loadCompletedPage(null, signal);

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <Card aria-labelledby="recent-heading" className="animate-fade-up [animation-delay:240ms]">
      <CardHeader id="recent-heading" title="Recent activity" />
      {children}
    </Card>
  );
}

function Skeleton() {
  return (
    <div role="status" aria-label="Loading recent activity" className="flex flex-col gap-3">
      {Array.from({ length: 3 }, (_, i) => (
        <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
      ))}
    </div>
  );
}

/**
 * The user's most recent COMPLETED workouts, five to start, with "Load more" following the API's
 * own cursor. The first page is its own request (loading, error and retry here, apart from the
 * other dashboard cards); later pages are fetched one at a time and a failed one keeps what is
 * already shown.
 */
export function RecentActivity() {
  const first = useApiResource(loadFirstPage);
  if (first.status === "loading") {
    return (
      <Shell>
        <Skeleton />
      </Shell>
    );
  }
  if (first.status === "error") {
    return (
      <Shell>
        <ErrorState compact title="Could not load recent activity" error={first.error} onRetry={first.retry} />
      </Shell>
    );
  }
  return (
    <Shell>
      <ActivityList firstPage={first.data} />
    </Shell>
  );
}

function ActivityList({ firstPage }: { firstPage: SessionHistoryResponse }) {
  const { timeZone, refreshAuth } = useAuthInfo();
  const now = useNow(timeZone); // replaced at the user's midnight, so Today/Yesterday never go stale
  const [state, setState] = useState<ActivityState>(() => activityFromFirstPage(firstPage));
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<unknown>(null);
  const [announcement, setAnnouncement] = useState("");
  const [lock] = useState(createLock);
  const inFlight = useRef<AbortController | null>(null);
  const controlsRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  // Set when keyboard focus must be put back after the next render: the button this replaces can be
  // swapped for an error row, or removed on the last page, and focus would otherwise drop to the page.
  // `row` is the first newly loaded row, the fallback when no button is left.
  const restoreFocus = useRef<{ row: number } | null>(null);
  useEffect(() => {
    const wanted = restoreFocus.current;
    if (!wanted) return;
    restoreFocus.current = null;
    const button = controlsRef.current?.querySelector("button");
    const row = listRef.current?.children[wanted.row] as HTMLElement | undefined;
    (button ?? row)?.focus();
  });

  // Leaving the page cancels a page that is still loading, and its answer is never applied.
  useEffect(() => () => inFlight.current?.abort(), []);

  async function loadMore() {
    const cursor = state.cursor;
    if (cursor === null || lock.busy) return; // no more pages, or one is already being fetched
    const shown = state.items.length;
    if (controlsRef.current?.contains(document.activeElement)) restoreFocus.current = { row: shown };
    setLoadingMore(true);
    setMoreError(null);
    setAnnouncement("Loading more workouts…");
    const controller = new AbortController();
    inFlight.current = controller;
    await lock.run(async () => {
      try {
        const page = await loadCompletedPage(cursor, controller.signal);
        if (controller.signal.aborted) return;
        const next = activityAfterPage(state, page); // one request at a time, so `state` is still current
        if (restoreFocus.current === null && controlsRef.current?.contains(document.activeElement)) restoreFocus.current = { row: shown };
        setState(next);
        setAnnouncement(describeLoaded(next.items.length - shown, next.cursor !== null));
      } catch (error) {
        if (controller.signal.aborted) return;
        if (controlsRef.current?.contains(document.activeElement)) restoreFocus.current = { row: shown };
        setMoreError(error); // what is shown stays as it was
        setAnnouncement("");
        // Same as the first page: an expired session sends the user to sign in instead of a retry that cannot work.
        if (isUnauthorized(error)) await refreshAuth();
      }
    });
    if (!controller.signal.aborted) setLoadingMore(false);
  }

  if (isHistoryEmpty(state)) {
    return (
      <EmptyState
        icon={<History className="size-5" aria-hidden="true" />}
        title="No workouts yet"
        description="Completed workouts will appear here."
      />
    );
  }

  return (
    <>
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>
      {state.items.length === 0 ? (
        <p className="text-sm text-fg-muted">No completed workouts to show yet. Load more to look further back.</p>
      ) : (
        <ul ref={listRef} aria-busy={loadingMore} className="divide-y divide-border">
          {state.items.map((session) => {
            const item = describeActivity(session, timeZone, now);
            return (
              <li key={item.id} tabIndex={-1} className="flex flex-col gap-0.5 py-3 outline-none first:pt-0 last:pb-0">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 break-words text-sm font-medium">{item.title}</span>
                  <time dateTime={item.isoDate} className="shrink-0 text-xs text-fg-muted">
                    {item.dateLabel}
                  </time>
                </div>
                <p className="flex flex-wrap items-center gap-x-1.5 text-xs tabular-nums text-fg-muted">
                  {item.duration ? (
                    <span className="inline-flex items-center gap-1">
                      <Clock className="size-3" aria-hidden="true" />
                      {item.duration}
                    </span>
                  ) : null}
                  {item.duration && item.summary ? <span aria-hidden="true">·</span> : null}
                  {item.summary ? <span>{item.summary}</span> : null}
                </p>
              </li>
            );
          })}
        </ul>
      )}
      <div ref={controlsRef}>
        {moreError !== null ? (
          <div className="mt-3">
            <ErrorState compact title="Could not load more activity" error={moreError} onRetry={() => void loadMore()} />
          </div>
        ) : state.cursor !== null ? (
          <Button
            variant="secondary"
            className="mt-3 w-full"
            aria-disabled={loadingMore || undefined}
            aria-busy={loadingMore || undefined}
            onClick={() => void loadMore()}
          >
            {loadingMore ? "Loading…" : "Load more"}
          </Button>
        ) : null}
      </div>
    </>
  );
}

function useAuthInfo() {
  const auth = useAuth();
  return { timeZone: auth.status === "authenticated" ? auth.user.timezone : null, refreshAuth: auth.refreshAuth };
}
