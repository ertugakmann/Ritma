import { CalendarCheck, Dumbbell, Flame, Trophy } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { ProgressBar } from "@/components/ui/progress-bar";
import type { StreakOverview as StreakOverviewData } from "@/types/dashboard";

function Stat({
  label,
  value,
  unit,
  icon,
}: {
  label: string;
  value: number;
  unit?: string;
  icon: ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="flex items-center gap-1.5 text-xs text-fg-muted">
        {icon}
        <span className="truncate">{label}</span>
      </dt>
      <dd className="flex items-baseline gap-1">
        <span
          className="text-stat font-semibold tabular-nums"
        >
          {value}
        </span>
        {unit ? <span className="text-sm text-fg-muted max-[420px]:hidden">{unit}</span> : null}
      </dd>
    </div>
  );
}

export function StreakOverview({ data }: { data: StreakOverviewData }) {
  return (
    <Card aria-labelledby="streak-heading" className="animate-fade-up">
      <CardHeader
        id="streak-heading"
        title="Streak"
        action={<Badge tone="warning">Mock data</Badge>}
      />
      <dl className="grid grid-cols-3 gap-3 sm:gap-6">
        <Stat
          label="Current"
          value={data.currentStreakSessions}
          unit="sessions"
          icon={<Flame className="size-3.5 text-warning" aria-hidden="true" />}
        />
        <Stat
          label="Longest"
          value={data.longestStreakSessions}
          unit="sessions"
          icon={<Trophy className="size-3.5" aria-hidden="true" />}
        />
        <Stat
          label="Workouts"
          value={data.totalCompletedWorkouts}
          icon={<Dumbbell className="size-3.5" aria-hidden="true" />}
        />
      </dl>
      <p className="mt-3 text-xs text-fg-subtle">
        Streak = consecutive planned sessions completed. Rest days don&apos;t break it.
      </p>
      <div className="mt-4 border-t border-border pt-4">
        <div className="mb-2 flex items-center justify-between text-sm">
          <span className="flex items-center gap-1.5 text-fg-muted">
            <CalendarCheck className="size-3.5" aria-hidden="true" />
            Weekly consistency
          </span>
          <span className="font-medium tabular-nums">{data.consistencyPercent}%</span>
        </div>
        <ProgressBar
          value={data.consistencyPercent}
          label={`Weekly consistency over the last ${data.consistencyWindowWeeks} weeks`}
        />
        <p className="mt-2 text-xs text-fg-subtle">
          Planned sessions completed, last {data.consistencyWindowWeeks} weeks
        </p>
      </div>
    </Card>
  );
}
