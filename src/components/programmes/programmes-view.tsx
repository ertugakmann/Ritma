"use client";

import { ClipboardList, Moon } from "lucide-react";
import { useCallback } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { getProgramme, listProgrammes } from "@/lib/api/programmes";
import { useApiResource } from "@/lib/api/use-resource";
import { buildWeekSchedule } from "@/lib/programmes/schedule";
import type { ScheduleDay, ScheduleRow } from "@/lib/programmes/schedule";
import type { ProgrammeResponse, ProgrammeStatus } from "@/types/workouts";

// Module-level, so the reference never changes and the request is not repeated on re-render.
const loadProgrammes = (signal: AbortSignal) => listProgrammes({ signal });

const STATUS_LABEL: Record<ProgrammeStatus, string> = { draft: "Draft", active: "Active", archived: "Archived" };

function SkeletonCard({ title, rows, label }: { title: string; rows: number; label: string }) {
  return (
    <Card aria-label={title}>
      <div role="status" aria-label={label}>
        <div className="mb-4 h-5 w-32 animate-pulse-soft rounded-md bg-surface-raised" aria-hidden="true" />
        <div className="flex flex-col gap-3" aria-hidden="true">
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" />
          ))}
        </div>
      </div>
    </Card>
  );
}

function DayExercises({ day }: { day: ScheduleDay }) {
  return (
    <div className="min-w-0">
      <p className="font-medium">{day.name}</p>
      {day.exercises.length === 0 ? (
        <p className="mt-1 text-sm text-fg-subtle">No exercises planned.</p>
      ) : (
        <ol className="mt-2 divide-y divide-border rounded-control border border-border bg-surface">
          {day.exercises.map((exercise) => (
            <li key={exercise.id} className="flex items-baseline justify-between gap-3 px-3.5 py-2.5">
              <div className="min-w-0">
                <span className="break-words text-sm">{exercise.name}</span>
                {exercise.rest ? <span className="block text-xs text-fg-subtle">Rest {exercise.rest}</span> : null}
              </div>
              <span className="shrink-0 text-right text-sm tabular-nums text-fg-muted">
                {exercise.sets}
                {exercise.weight ? ` · ${exercise.weight}` : ""}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function WeekSchedule({ rows }: { rows: ScheduleRow[] }) {
  return (
    <ul className="divide-y divide-border">
      {rows.map((row) => (
        <li key={row.weekday} className="flex flex-col gap-1.5 py-3 first:pt-0 last:pb-0 sm:grid sm:grid-cols-[7rem_1fr] sm:gap-4">
          <span className="text-sm font-medium text-fg-muted">{row.weekdayName}</span>
          {row.day ? (
            <DayExercises day={row.day} />
          ) : (
            <p className="flex items-center gap-1.5 text-sm text-fg-subtle">
              <Moon className="size-4" aria-hidden="true" />
              Rest day
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

/** The active programme's schedule: its own request, loading, error and retry. */
function ActiveProgramme({ programme }: { programme: ProgrammeResponse }) {
  const { id } = programme;
  // Changes only when the active programme does, so a reload of the list refetches nothing.
  const load = useCallback(
    async (signal: AbortSignal) => {
      const detail = await getProgramme(id, { signal });
      return buildWeekSchedule(detail.days); // a malformed schedule throws here: a normal load error
    },
    [id],
  );
  const resource = useApiResource(load);

  let body;
  if (resource.status === "loading") {
    body = (
      <div role="status" aria-label="Loading the weekly schedule" className="flex flex-col gap-3" aria-busy="true">
        {Array.from({ length: 7 }, (_, i) => (
          <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
        ))}
      </div>
    );
  } else if (resource.status === "error") {
    body = (
      <ErrorState compact title="Could not load the weekly schedule" error={resource.error} onRetry={resource.retry} />
    );
  } else if (resource.data.every((row) => row.day === null)) {
    body = (
      <EmptyState
        icon={<ClipboardList className="size-5" aria-hidden="true" />}
        title="No scheduled days"
        description="This programme has no training days yet, so every day is a rest day."
      />
    );
  } else {
    body = <WeekSchedule rows={resource.data} />;
  }

  return (
    <Card aria-labelledby="active-programme-heading" className="animate-fade-up">
      <CardHeader id="active-programme-heading" title="Active programme" action={<Badge tone="accent">Active</Badge>} />
      <p className="mb-4 break-words text-xl font-semibold tracking-tight">{programme.name}</p>
      {body}
    </Card>
  );
}

function OtherProgrammes({ programmes }: { programmes: ProgrammeResponse[] }) {
  return (
    <Card aria-labelledby="other-programmes-heading" className="animate-fade-up [animation-delay:60ms]">
      <CardHeader id="other-programmes-heading" title="Other programmes" />
      <ul className="divide-y divide-border">
        {programmes.map((programme) => (
          <li key={programme.id} className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
            <span className="min-w-0 break-words text-sm font-medium">{programme.name}</span>
            <Badge>{STATUS_LABEL[programme.status]}</Badge>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/**
 * Owns the programme list. The active programme (at most one) fetches its own schedule, so a
 * failed schedule retries on its own; the other programmes are only listed, never fetched.
 */
export function ProgrammesView() {
  const list = useApiResource(loadProgrammes);

  if (list.status === "loading") {
    return <SkeletonCard title="Active programme" rows={4} label="Loading programmes" />;
  }
  if (list.status === "error") {
    return (
      <Card aria-labelledby="programmes-error-heading">
        <CardHeader id="programmes-error-heading" title="Your programmes" />
        <ErrorState title="Could not load your programmes" error={list.error} onRetry={list.retry} />
      </Card>
    );
  }
  if (list.data.length === 0) {
    return (
      <Card aria-labelledby="no-programmes-heading">
        <CardHeader id="no-programmes-heading" title="Your programmes" />
        <EmptyState
          icon={<ClipboardList className="size-5" aria-hidden="true" />}
          title="No programmes yet"
          description="Your programmes and their weekly schedules will appear here."
        />
      </Card>
    );
  }

  const active = list.data.find((p) => p.status === "active") ?? null;
  const others = list.data.filter((p) => p !== active);
  return (
    <>
      {active ? (
        <ActiveProgramme programme={active} />
      ) : (
        <Card aria-labelledby="no-active-heading">
          <CardHeader id="no-active-heading" title="Active programme" />
          <EmptyState
            icon={<ClipboardList className="size-5" aria-hidden="true" />}
            title="No active programme"
            description="Activate a programme to see its weekly schedule here."
          />
        </Card>
      )}
      {others.length > 0 ? <OtherProgrammes programmes={others} /> : null}
    </>
  );
}
