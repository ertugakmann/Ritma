import { Trophy } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import type { ApiResource } from "@/lib/api/use-resource";
import type { ExerciseRecords } from "@/lib/progress/records";

/** One exercise's worth: lists are usually short, and a longer one grows downwards rather than collapsing. */
function RecordsSkeleton() {
  return (
    <div role="status" aria-label="Loading personal records">
      <div aria-hidden="true">
        <div className="h-5 w-36 animate-pulse-soft rounded-md bg-surface-raised" />
        <div className="mt-3 grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-4">
          {[0, 1, 2, 3].map((j) => (
            <div key={j} className="flex flex-col gap-1.5">
              <div className="h-3 w-20 animate-pulse-soft rounded-full bg-surface-raised" />
              <div className="h-6 w-16 animate-pulse-soft rounded-md bg-surface-raised" />
              <div className="h-3 w-24 animate-pulse-soft rounded-full bg-surface-raised" />
              {/* The detail line wraps onto a second line in the narrow mobile columns. */}
              <div className="h-3 w-16 animate-pulse-soft rounded-full bg-surface-raised sm:hidden" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ExerciseBlock({ exercise }: { exercise: ExerciseRecords }) {
  return (
    <li className="py-4 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h3 className="min-w-0 break-words text-base font-medium">{exercise.name}</h3>
        {exercise.removed ? <span className="text-xs text-fg-subtle">No longer in your exercises</span> : null}
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-4">
        {exercise.metrics.map((metric) => (
          <div key={metric.kind} className="flex min-w-0 flex-col gap-0.5">
            <dt className="text-xs text-fg-muted">{metric.label}</dt>
            <dd className="text-lg font-semibold tabular-nums">
              {metric.estimate ? <span aria-hidden="true">≈ </span> : null}
              {metric.value}
            </dd>
            <dd className="text-xs text-fg-subtle">{metric.detail}</dd>
          </div>
        ))}
      </dl>
    </li>
  );
}

/**
 * Shows the records resource that RecordsAndTrends loads. It does not fetch itself, because
 * the exercise picker below it needs the very same response.
 */
export function PersonalRecords({ resource }: { resource: ApiResource<ExerciseRecords[]> }) {
  let body;
  if (resource.status === "loading") {
    body = <RecordsSkeleton />;
  } else if (resource.status === "error") {
    body = (
      <ErrorState
        compact
        title="Could not load your personal records"
        error={resource.error}
        onRetry={resource.retry}
      />
    );
  } else if (resource.data.length === 0) {
    body = (
      <EmptyState
        icon={<Trophy className="size-5" aria-hidden="true" />}
        title="No personal records yet"
        description="Complete a workout with logged sets to start tracking your records."
      />
    );
  } else {
    body = (
      <ul className="divide-y divide-border">
        {resource.data.map((exercise) => (
          <ExerciseBlock key={exercise.key} exercise={exercise} />
        ))}
      </ul>
    );
  }

  return (
    <Card aria-labelledby="personal-records-heading" className="animate-fade-up [animation-delay:60ms]">
      <CardHeader id="personal-records-heading" title="Personal records" />
      {body}
    </Card>
  );
}
