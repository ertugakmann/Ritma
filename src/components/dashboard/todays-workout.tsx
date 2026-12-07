import { ArrowRight, Clock, Layers, ListChecks, Moon } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button-link";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { summarizeProgrammeDay } from "@/features/programmes/summary";
import { formatMinutes } from "@/lib/format";
import type { ProgrammeDay } from "@/types/programme";

const PREVIEW_LIMIT = 5;

function Meta({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-center gap-1.5 text-sm text-fg-muted">
      {icon}
      {children}
    </li>
  );
}

export function TodaysWorkout({ workout }: { workout: ProgrammeDay | null }) {
  if (!workout) {
    return (
      <Card aria-labelledby="today-heading" className="animate-fade-up">
        <CardHeader id="today-heading" title="Today's workout" />
        <EmptyState
          icon={<Moon className="size-5" aria-hidden="true" />}
          title="Rest day"
          description="Nothing is scheduled today. Recovery is part of the plan."
        />
      </Card>
    );
  }

  const { exerciseCount, totalPlannedSets } = summarizeProgrammeDay(workout);
  const preview = workout.exercises.slice(0, PREVIEW_LIMIT);
  const hidden = workout.exercises.length - preview.length;

  return (
    <Card
      aria-labelledby="today-heading"
      className="animate-fade-up border-border-strong bg-surface-raised/60 [animation-delay:60ms]"
    >
      <CardHeader
        id="today-heading"
        title="Today's workout"
        action={<Badge tone="accent">Scheduled</Badge>}
      />
      <p className="text-2xl font-semibold tracking-tight">{workout.name}</p>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
        <Meta icon={<ListChecks className="size-4" aria-hidden="true" />}>
          {exerciseCount} exercises
        </Meta>
        <Meta icon={<Layers className="size-4" aria-hidden="true" />}>
          {totalPlannedSets} sets
        </Meta>
        <Meta icon={<Clock className="size-4" aria-hidden="true" />}>
          ~{formatMinutes(workout.estimatedMinutes)}
        </Meta>
      </ul>

      <ol className="mt-5 divide-y divide-border rounded-control border border-border bg-surface">
        {preview.map((exercise) => (
          <li
            key={exercise.id}
            className="flex items-center justify-between gap-3 px-3.5 py-3"
          >
            <span className="min-w-0 truncate text-base">{exercise.name}</span>
            <span className="shrink-0 text-sm tabular-nums text-fg-muted">
              {exercise.plannedSets} × {exercise.repTarget}
            </span>
          </li>
        ))}
        {hidden > 0 ? (
          <li className="px-3.5 py-2.5 text-sm text-fg-subtle">+{hidden} more</li>
        ) : null}
      </ol>

      <ButtonLink href="/workout/start" className="mt-5 w-full sm:w-auto sm:min-w-56">
        Start workout
        <ArrowRight className="size-5" aria-hidden="true" />
      </ButtonLink>
    </Card>
  );
}
