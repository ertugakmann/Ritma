import { BarChart3, Minus, TrendingDown, TrendingUp } from "lucide-react";
import { BarChart } from "@/components/ui/bar-chart";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import type { ApiResource } from "@/lib/api/use-resource";
import { cn } from "@/lib/cn";
import type { ChangeDirection, MetricView } from "@/lib/analytics/metric-view";

/** Room for the skeleton, the error and a loaded card alike, so the page does not jump. */
const BODY = "flex min-h-[21rem] flex-col justify-center";

function Skeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-label={label} className={BODY}>
      <div aria-hidden="true">
        <div className="h-8 w-44 animate-pulse-soft rounded-md bg-surface-raised" />
        <div className="mt-3 h-4 w-64 max-w-full animate-pulse-soft rounded-md bg-surface-raised" />
        <div className="mt-5 flex h-36 items-end gap-1">
          {[40, 65, 30, 80, 55, 70, 45, 60, 35, 75, 50, 85].map((height, i) => (
            <div key={i} className="flex-1 animate-pulse-soft rounded-sm bg-surface-raised" style={{ height: `${height}%` }} />
          ))}
        </div>
        <div className="mt-4 h-3 w-52 max-w-full animate-pulse-soft rounded-md bg-surface-raised" />
      </div>
    </div>
  );
}

const changeIcon: Record<ChangeDirection, typeof Minus> = { up: TrendingUp, down: TrendingDown, same: Minus };

interface MetricCardProps {
  /** Unique on the page: names the card's heading. */
  id: string;
  className?: string;
  title: string;
  resource: ApiResource<MetricView>;
  /** What the total covers, e.g. "in the last 12 weeks (this week so far included)". */
  coverage: string;
  /** What an empty range means for this measure. */
  empty: { title: string; description: string };
  /** A fixed caveat about how the measure is counted. */
  note: string;
}

/**
 * One measure over the selected range: its total, how the last full period compares, the bars,
 * and the same numbers as text. Everything shown is already worded by buildMetricView.
 */
export function MetricCard({ id, className, title, resource, coverage, empty, note }: MetricCardProps) {
  const headingId = `${id}-heading`;
  let body;
  if (resource.status === "loading") {
    body = <Skeleton label={`Loading ${title.toLowerCase()}`} />;
  } else if (resource.status === "error") {
    body = (
      <div className={BODY}>
        <ErrorState compact title={`Could not load ${title.toLowerCase()}`} error={resource.error} onRetry={resource.retry} />
      </div>
    );
  } else {
    const view = resource.data;
    const ChangeIcon = view.comparisonDirection ? changeIcon[view.comparisonDirection] : null;
    body = (
      <div className={BODY}>
        <p>
          <span className="text-2xl font-semibold tabular-nums">{view.totalText}</span>{" "}
          <span className="text-sm text-fg-muted">{coverage}</span>
        </p>
        {view.isEmpty ? (
          <div className="mt-4">
            <EmptyState icon={<BarChart3 className="size-5" aria-hidden="true" />} title={empty.title} description={empty.description} />
          </div>
        ) : (
          <>
            {view.comparisonText && ChangeIcon ? (
              <p className={cn("mt-1.5 flex items-start gap-1.5 text-sm", view.comparisonDirection === "up" ? "text-accent" : "text-fg-muted")}>
                <ChangeIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <span>{view.comparisonText}</span>
              </p>
            ) : null}
            <BarChart tall className="mt-5 px-1" points={view.points} label={view.chartLabel} />
            <ul className="mt-4 flex flex-col gap-1 text-xs text-fg-muted">
              {[view.currentText && `${view.currentText} (not complete yet, so left out of the average and comparison)`, view.averageText, view.bestText]
                .filter((line): line is string => Boolean(line))
                .map((line) => (
                  <li key={line}>{line}</li>
                ))}
            </ul>
            <details className="mt-3 rounded-control border border-border">
              <summary className="min-h-10 cursor-pointer px-3.5 py-2.5 text-sm text-fg-muted">
                {view.chartLabel} as a list ({view.rows.length})
              </summary>
              <ol
                tabIndex={0}
                aria-label={`${view.chartLabel}, newest first`}
                className="max-h-72 divide-y divide-border overflow-y-auto border-t border-border"
              >
                {view.rows.map((row) => (
                  <li key={row.key} className="flex flex-wrap items-baseline justify-between gap-x-3 px-3.5 py-2.5">
                    <span className="text-sm">
                      {row.label}
                      {row.isCurrent ? <span className="text-fg-subtle"> · in progress</span> : null}
                    </span>
                    <span className="text-sm font-medium tabular-nums">{row.valueText}</span>
                  </li>
                ))}
              </ol>
            </details>
          </>
        )}
        <p className="mt-3 text-xs text-fg-subtle">{note}</p>
      </div>
    );
  }

  return (
    <Card aria-labelledby={headingId} className={cn("animate-fade-up", className)}>
      <CardHeader id={headingId} title={title} />
      {body}
    </Card>
  );
}
