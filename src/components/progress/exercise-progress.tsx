"use client";

import { LineChart } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { SelectField } from "@/components/auth/auth-parts";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { getExerciseProgress } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";
import type { ApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/cn";
import { DEFAULT_RANGE, RANGE_PRESETS, dateRangeForDays } from "@/lib/dates";
import type { RangePreset } from "@/lib/dates";
import { formatCalendarDateWithYear } from "@/lib/format";
import { exerciseOptions } from "@/lib/progress/records";
import type { ExerciseRecords } from "@/lib/progress/records";
import { buildTrend } from "@/lib/progress/trend";
import type { Trend } from "@/lib/progress/trend";
import { TREND_CHART_HEIGHT, TrendChart } from "./trend-chart";

/** Room for loading, empty and error, matched to a loaded chart so the card does not jump. */
const BODY = "flex min-h-[18.75rem] flex-col justify-center sm:min-h-[17.75rem]";

function TrendSkeleton() {
  return (
    <div role="status" aria-label="Loading exercise history" className={BODY}>
      <div aria-hidden="true">
        <div className="h-5 w-44 animate-pulse-soft rounded-md bg-surface-raised" />
        <div className="mt-2 h-4 w-60 max-w-full animate-pulse-soft rounded-md bg-surface-raised" />
        <div className="mt-3 animate-pulse-soft rounded-control bg-surface-raised" style={{ height: TREND_CHART_HEIGHT }} />
      </div>
    </div>
  );
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

function TrendView({ trend, days }: { trend: Trend; days: number }) {
  const { points } = trend;
  const first = points[0];
  const last = points[points.length - 1];
  const title = trend.metric === "weight" ? "Top weight per session (kg)" : "Most reps in a set per session";
  const summary =
    points.length === 1
      ? `${title}: one session, ${last.valueText} on ${formatCalendarDateWithYear(last.date)}.`
      : `${title}: ${plural(points.length, "session", "sessions")}, from ${first.valueText} on ${formatCalendarDateWithYear(first.date)} to ${last.valueText} on ${formatCalendarDateWithYear(last.date)}.`;
  const newestFirst = useMemo(() => [...points].reverse(), [points]);

  return (
    <div>
      <h3 className="text-sm font-medium">{title}</h3>
      <p className="mt-0.5 text-xs text-fg-muted">
        {plural(points.length, "session", "sessions")} in the last {days} days · latest {last.valueText}, {formatCalendarDateWithYear(last.date)}
      </p>
      <TrendChart className="mt-3" points={points} labelsHaveYear={trend.showYear} label={title} summary={summary} />
      {trend.withoutWeight > 0 ? (
        <p className="mt-2 text-xs text-fg-subtle">
          {plural(trend.withoutWeight, "session", "sessions")} without a recorded weight {trend.withoutWeight === 1 ? "is" : "are"} not shown.
        </p>
      ) : null}
      <details className="mt-3 rounded-control border border-border">
        <summary className="min-h-10 cursor-pointer px-3.5 py-2.5 text-sm text-fg-muted">
          Session details ({points.length})
        </summary>
        <ol
          tabIndex={0}
          aria-label="Sessions, newest first"
          className="max-h-72 divide-y divide-border overflow-y-auto border-t border-border"
        >
          {newestFirst.map((p) => (
            <li key={p.key} className="px-3.5 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-sm">{formatCalendarDateWithYear(p.date)}</span>
                <span className="text-sm font-medium tabular-nums">{p.valueText}</span>
              </div>
              <p className="text-xs text-fg-subtle">{p.extras.join(" · ")}</p>
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}

/** One exercise over one date range: its own request, loading, error and retry. */
function ExerciseTrend({ exerciseId, from, to, days }: { exerciseId: number; from: string; to: string; days: number }) {
  // Changes only when the exercise or the range does, so nothing is refetched otherwise.
  const load = useCallback(
    async (signal: AbortSignal) => {
      const response = await getExerciseProgress(exerciseId, { from, to }, { signal });
      return buildTrend(response.points); // a malformed value throws here: a normal load error
    },
    [exerciseId, from, to],
  );
  const resource = useApiResource(load);

  if (resource.status === "loading") return <TrendSkeleton />;
  if (resource.status === "error") {
    return (
      <div className={BODY}>
        <ErrorState compact title="Could not load exercise history" error={resource.error} onRetry={resource.retry} />
      </div>
    );
  }
  if (resource.data === null) {
    return (
      <div className={BODY}>
        <EmptyState
          icon={<LineChart className="size-5" aria-hidden="true" />}
          title="No sessions in this period"
          description={`Nothing was logged for this exercise in the last ${days} days. Try a longer range.`}
        />
      </div>
    );
  }
  return <TrendView trend={resource.data} days={days} />;
}

function ExerciseProgressBody({ records, timeZone }: { records: ExerciseRecords[]; timeZone: string }) {
  const options = useMemo(() => exerciseOptions(records), [records]);
  const [chosen, setChosen] = useState<number | null>(null);
  const [days, setDays] = useState<RangePreset>(DEFAULT_RANGE);
  // "Today" is the user's today (their profile timezone), taken when the range is chosen.
  const range = useMemo(() => dateRangeForDays(days, timeZone, new Date()), [days, timeZone]);

  // Keep the choice valid if the records are reloaded; start with the most recently trained.
  const selected = options.find((o) => o.id === chosen)?.id ?? options[0]?.id ?? null;

  let body;
  if (selected === null) {
    body = (
      <EmptyState
        icon={<LineChart className="size-5" aria-hidden="true" />}
        title="No exercise history yet"
        description="Once you log sets for an exercise, you can follow its progress here."
      />
    );
  } else {
    body = (
      <>
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="sm:w-72">
            <SelectField label="Exercise" value={selected} onChange={(e) => setChosen(Number(e.target.value))}>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </SelectField>
          </div>
          <div role="group" aria-label="Date range" className="grid grid-cols-3 gap-1 rounded-control bg-surface-raised p-1 sm:w-72">
            {RANGE_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                aria-pressed={preset === days}
                onClick={() => setDays(preset)}
                className={cn(
                  "min-h-10 rounded-[calc(var(--radius-control)-2px)] px-2 text-sm font-medium transition",
                  preset === days ? "bg-surface text-fg shadow-sm" : "text-fg-muted hover:text-fg",
                )}
              >
                {preset} days
              </button>
            ))}
          </div>
        </div>
        <div className="mt-5">
          <ExerciseTrend exerciseId={selected} from={range.from} to={range.to} days={days} />
        </div>
      </>
    );
  }

  return (
    <Card aria-labelledby="exercise-progress-heading" className="animate-fade-up [animation-delay:120ms]">
      <CardHeader id="exercise-progress-heading" title="Exercise progress" />
      {body}
    </Card>
  );
}

/**
 * Pick an exercise and a date range, and see its history. The picker is built from the
 * personal-records response that RecordsAndTrends already loaded, so nothing is fetched until
 * that has succeeded; if it failed, the records card shows the error and its retry.
 */
export function ExerciseProgress({ records }: { records: ApiResource<ExerciseRecords[]> }) {
  const auth = useAuth();
  if (records.status !== "success" || auth.status !== "authenticated") return null;
  return <ExerciseProgressBody records={records.data} timeZone={auth.user.timezone} />;
}
