"use client";

import { CalendarCheck, Clock, Dumbbell } from "lucide-react";
import { ErrorState } from "@/components/ui/error-state";
import { getProgressSummary } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";
import { durationParts } from "@/lib/format";
import { Stat, StatSkeleton } from "./stat";

const loadSummary = (signal: AbortSignal) => getProgressSummary({ signal });

const GRID = "grid grid-cols-3 gap-3 sm:gap-6";

export function SummarySection() {
  const resource = useApiResource(loadSummary);

  if (resource.status === "loading") {
    return (
      <div role="status" aria-label="Loading training summary">
        <div className={GRID}>
          <StatSkeleton />
          <StatSkeleton />
          <StatSkeleton />
        </div>
      </div>
    );
  }
  if (resource.status === "error") {
    return <ErrorState compact title="Could not load your training summary" error={resource.error} onRetry={resource.retry} />;
  }

  const { data } = resource;
  const average = durationParts(data.average_duration_seconds);
  const total = durationParts(data.total_training_seconds);
  return (
    <dl className={GRID}>
      <Stat
        label="Workouts"
        value={data.total_completed_sessions}
        icon={<Dumbbell className="size-3.5" aria-hidden="true" />}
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
  );
}
