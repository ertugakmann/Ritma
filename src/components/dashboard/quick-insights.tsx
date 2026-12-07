import { Card, CardHeader } from "@/components/ui/card";
import { ProgressBar } from "@/components/ui/progress-bar";
import { cn } from "@/lib/cn";
import type { QuickInsights as QuickInsightsData } from "@/types/dashboard";

function WeeklyFrequency({ data }: { data: QuickInsightsData }) {
  const peak = Math.max(...data.recentWeeks.map((w) => w.sessions), 1);
  return (
    <div>
      <h3 className="text-xs font-medium text-fg-muted">Training frequency</h3>
      <p className="mt-1 text-sm">
        <span className="text-xl font-semibold tabular-nums">
          {data.completedSessionsThisWeek}
        </span>{" "}
        <span className="text-fg-muted">
          of {data.plannedSessionsThisWeek} sessions this week
        </span>
      </p>
      <ProgressBar
        className="mt-2"
        value={data.completedSessionsThisWeek}
        max={data.plannedSessionsThisWeek}
        label="Sessions completed this week"
      />
      <ul className="mt-5 flex h-20 items-end gap-2" aria-label="Sessions per week">
        {data.recentWeeks.map((week) => (
          <li key={week.label} className="flex h-full flex-1 flex-col items-center justify-end gap-1.5">
            <span className="text-xs tabular-nums text-fg-muted">{week.sessions}</span>
            <span
              className={cn(
                "w-full rounded-sm",
                week.isCurrent ? "bg-accent" : "bg-border-strong",
              )}
              style={{ height: `${(week.sessions / peak) * 100}%`, minHeight: 4 }}
            />
            <span className="text-[10px] text-fg-subtle">{week.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MuscleVolume({ data }: { data: QuickInsightsData }) {
  const peak = Math.max(...data.muscleVolume.map((m) => m.sets), 1);
  return (
    <div>
      <h3 className="text-xs font-medium text-fg-muted">Sets by muscle group · last 7 days</h3>
      {data.muscleVolume.length === 0 ? (
        <p className="mt-3 text-sm text-fg-muted">No sets recorded in the last 7 days.</p>
      ) : null}
      <ul className="mt-3 flex flex-col gap-3">
        {data.muscleVolume.map(({ muscleGroup, sets }) => (
          <li key={muscleGroup} className="grid grid-cols-[4.5rem_1fr_3.5rem] items-center gap-3">
            <span className="text-sm capitalize">{muscleGroup}</span>
            <ProgressBar value={sets} max={peak} label={`${muscleGroup} sets this week`} />
            <span className="text-right text-xs tabular-nums text-fg-muted">{sets} sets</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function QuickInsights({ data }: { data: QuickInsightsData }) {
  return (
    <Card aria-labelledby="insights-heading" className="animate-fade-up [animation-delay:180ms]">
      <CardHeader id="insights-heading" title="Quick insights" />
      <div className="grid gap-6 sm:grid-cols-2 sm:gap-8">
        <WeeklyFrequency data={data} />
        <MuscleVolume data={data} />
      </div>
    </Card>
  );
}
