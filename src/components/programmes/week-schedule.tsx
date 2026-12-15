import { Moon } from "lucide-react";
import type { ScheduleDay, ScheduleRow } from "@/lib/programmes/schedule";

function DayExercises({ day }: { day: ScheduleDay }) {
  return (
    <div className="min-w-0">
      <p className="break-words font-medium">{day.name}</p>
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

/** A programme's week, Monday first, read-only: training days with their exercises, the rest as rest days. */
export function WeekSchedule({ rows }: { rows: ScheduleRow[] }) {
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

/** Placeholder rows while a schedule loads. */
export function ScheduleSkeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-label={label} className="flex flex-col gap-3" aria-busy="true">
      {Array.from({ length: 7 }, (_, i) => (
        <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
      ))}
    </div>
  );
}
