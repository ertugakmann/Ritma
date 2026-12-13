"use client";

import { Card, CardHeader } from "@/components/ui/card";
import { BarChart } from "@/components/ui/bar-chart";
import { ErrorState } from "@/components/ui/error-state";
import { frequencyChartPoints } from "@/lib/analytics/chart-data";
import { getWorkoutFrequency } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";

const WEEKS_SHOWN = 6;

// Module-level, so the reference never changes and the request is not repeated on re-render.
// Building the chart data here means a malformed date becomes a normal load error.
const loadFrequency = async (signal: AbortSignal) => {
  const { buckets } = await getWorkoutFrequency({ granularity: "week" }, { signal });
  return frequencyChartPoints(buckets, "week", WEEKS_SHOWN);
};

/** Keeps the loading, loaded and error states the same height, so the card never jumps. */
const BODY = "flex min-h-[8.25rem] flex-col justify-center";

function FrequencySkeleton() {
  return (
    <div role="status" aria-label="Loading training frequency" className={BODY}>
      <div className="flex h-7 items-center">
        <div className="h-5 w-40 animate-pulse-soft rounded-md bg-surface-raised" />
      </div>
      <div className="mt-5 flex h-20 items-end gap-2" aria-hidden="true">
        {[40, 65, 30, 80, 55, 70].map((height, i) => (
          <div key={i} className="flex-1 animate-pulse-soft rounded-sm bg-surface-raised" style={{ height: `${height}%` }} />
        ))}
      </div>
    </div>
  );
}

function TrainingFrequency() {
  const resource = useApiResource(loadFrequency);

  if (resource.status === "loading") return <FrequencySkeleton />;
  if (resource.status === "error") {
    return (
      <div className={BODY}>
        <ErrorState compact title="Could not load training frequency" error={resource.error} onRetry={resource.retry} />
      </div>
    );
  }

  const points = resource.data;
  const thisWeek = points[points.length - 1]?.value ?? 0;
  return (
    <div className={BODY}>
      <p className="text-sm">
        <span className="text-xl font-semibold tabular-nums">{thisWeek}</span>{" "}
        <span className="text-fg-muted">{thisWeek === 1 ? "session" : "sessions"} this week</span>
      </p>
      <BarChart className="mt-5" points={points} label="Sessions per week" />
    </div>
  );
}

export function QuickInsights() {
  return (
    <Card aria-labelledby="insights-heading" className="animate-fade-up [animation-delay:180ms]">
      <CardHeader id="insights-heading" title="Quick insights" />
      <h3 className="mb-1 text-xs font-medium text-fg-muted">Training frequency</h3>
      <TrainingFrequency />
    </Card>
  );
}
