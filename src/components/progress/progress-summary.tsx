"use client";

import { CalendarCheck, Clock, Dumbbell, ListChecks } from "lucide-react";
import { Stat, StatSkeleton } from "@/components/dashboard/stat";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { getProgressSummary } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";
import { durationParts, formatCalendarDateWithYear } from "@/lib/format";

// Module-level, so the reference never changes and the request is not repeated on re-render.
// The date is formatted here, not while rendering: a malformed date from the API then becomes
// a normal load error instead of crashing the page.
const loadSummary = async (signal: AbortSignal) => {
  const data = await getProgressSummary({ signal });
  const lastSession = data.last_session_date ? formatCalendarDateWithYear(data.last_session_date) : null;
  return { data, lastSession };
};

const GRID = "grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-4 sm:gap-x-6";

// Two rows of stats on small screens, one row from `sm` up, plus the note: the loading, loaded
// and error states all fill this much, so the card does not change height.
const BODY = "flex min-h-42 flex-col justify-center sm:min-h-23";

// The skeleton reserves the longest note, so both notes are one short line at any width.
const NOTE_PLACEHOLDER = "Last session: 30 Dec 2026";

export function ProgressSummary() {
  const resource = useApiResource(loadSummary);

  let body;
  if (resource.status === "loading") {
    body = (
      <div role="status" aria-label="Loading progress summary">
        <div className={GRID}>
          <StatSkeleton />
          <StatSkeleton />
          <StatSkeleton />
          <StatSkeleton />
        </div>
        <p aria-hidden="true" className="invisible mt-4 text-sm">
          {NOTE_PLACEHOLDER}
        </p>
      </div>
    );
  } else if (resource.status === "error") {
    body = (
      <ErrorState
        compact
        title="Could not load your progress summary"
        error={resource.error}
        onRetry={resource.retry}
      />
    );
  } else {
    const { data, lastSession } = resource.data;
    const average = durationParts(data.average_duration_seconds);
    const total = durationParts(data.total_training_seconds);
    body = (
      <>
        <dl className={GRID}>
          <Stat
            label="Workouts"
            value={data.total_completed_sessions}
            icon={<Dumbbell className="size-3.5" aria-hidden="true" />}
          />
          <Stat
            label="Exercises tracked"
            value={data.exercises_with_records}
            icon={<ListChecks className="size-3.5" aria-hidden="true" />}
          />
          <Stat
            label="Avg session"
            value={average.value}
            unit={average.unit}
            icon={<Clock className="size-3.5" aria-hidden="true" />}
          />
          <Stat
            label="Total time"
            value={total.value}
            unit={total.unit}
            icon={<CalendarCheck className="size-3.5" aria-hidden="true" />}
          />
        </dl>
        <p className="mt-4 text-sm text-fg-muted">
          {lastSession ? `Last session: ${lastSession}` : "No completed sessions yet."}
        </p>
      </>
    );
  }

  return (
    <Card aria-labelledby="progress-summary-heading" className="animate-fade-up">
      <CardHeader id="progress-summary-heading" title="Summary" />
      <div className={BODY}>{body}</div>
    </Card>
  );
}
