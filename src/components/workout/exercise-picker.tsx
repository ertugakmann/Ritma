"use client";

import { Search } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { listExercises } from "@/lib/api/exercises";
import { useApiResource } from "@/lib/api/use-resource";
import type { ExerciseResponse } from "@/types/workouts";

// Module-level, so the reference is stable: the list is fetched once, when the picker first mounts.
const loadExercises = (signal: AbortSignal) => listExercises({}, { signal });

const MAX_SHOWN = 50;

/** Case-insensitive "contains" over the already loaded list: no request per keystroke. */
export function filterExercises(exercises: readonly ExerciseResponse[], query: string): ExerciseResponse[] {
  const needle = query.trim().toLowerCase();
  return needle ? exercises.filter((e) => e.name.toLowerCase().includes(needle)) : [...exercises];
}

interface ExercisePickerProps {
  /** Entries already there, by exercise id, to show a hint (adding again is allowed). */
  inWorkout: ReadonlyMap<number, number>;
  /** Heading and hint wording; the defaults are the workout screen's. */
  title?: string;
  alreadyLabel?: string;
  busy: boolean;
  /** Whether the picker is showing. It stays mounted once opened, so the list is fetched once. */
  open: boolean;
  /** Resolves true when the backend confirmed the new entry; the picker then closes. */
  onPick: (exercise: ExerciseResponse) => Promise<boolean>;
  onClose: () => void;
}

/** Mount it only once it is first opened; it then fetches the exercise list a single time. */
export function ExercisePicker({
  inWorkout,
  title = "Add an exercise",
  alreadyLabel = "already in this workout",
  busy,
  open,
  onPick,
  onClose,
}: ExercisePickerProps) {
  const id = useId();
  const resource = useApiResource(loadExercises);
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);
  const loaded = resource.status === "success";
  // Opening the picker puts the keyboard in the search box (once the list is there).
  useEffect(() => {
    if (open && loaded) searchRef.current?.focus();
  }, [open, loaded]);
  const matches = useMemo(
    () => (resource.status === "success" ? filterExercises(resource.data, query) : []),
    [resource, query],
  );

  return (
    <Card
      aria-labelledby={`${id}-heading`}
      className="flex flex-col gap-3"
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id={`${id}-heading`} className="text-sm font-medium text-fg-muted">
          {title}
        </h2>
        <Button size="sm" variant="secondary" onClick={onClose}>
          Close
        </Button>
      </div>

      {resource.status === "loading" ? (
        <div role="status" aria-label="Loading exercises" className="flex flex-col gap-2">
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
          ))}
        </div>
      ) : resource.status === "error" ? (
        <ErrorState compact title="Could not load exercises" error={resource.error} onRetry={resource.retry} />
      ) : resource.data.length === 0 ? (
        <p className="text-sm text-fg-muted">There are no exercises to add yet.</p>
      ) : (
        <>
          <div className="relative">
            <label htmlFor={`${id}-search`} className="sr-only">
              Search exercises
            </label>
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-subtle" aria-hidden="true" />
            <input
              id={`${id}-search`}
              ref={searchRef}
              type="search"
              autoComplete="off"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search exercises"
              className="block min-h-12 w-full rounded-control border border-border-strong bg-surface-raised pr-3 pl-9 text-base text-fg placeholder:text-fg-subtle"
            />
          </div>
          {matches.length === 0 ? (
            <p role="status" className="text-sm text-fg-muted">
              No exercises match &ldquo;{query.trim()}&rdquo;.
            </p>
          ) : (
            <ul className="max-h-72 divide-y divide-border overflow-y-auto rounded-control border border-border bg-surface">
              {matches.slice(0, MAX_SHOWN).map((exercise) => {
                const already = inWorkout.get(exercise.id) ?? 0;
                return (
                  <li key={exercise.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                    <div className="min-w-0">
                      <p className="break-words text-sm">{exercise.name}</p>
                      <p className="text-xs text-fg-subtle">
                        {[exercise.muscle_group, exercise.equipment].filter(Boolean).join(" · ")}
                        {already > 0 ? `${exercise.muscle_group || exercise.equipment ? " · " : ""}${alreadyLabel}` : ""}
                      </p>
                    </div>
                    <Button
                      size="sm"
                      variant="secondary"
                      className="shrink-0"
                      aria-label={`Add ${exercise.name}`}
                      aria-disabled={busy || undefined}
                      onClick={() => void onPick(exercise)}
                    >
                      Add
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}
          {matches.length > MAX_SHOWN ? (
            <p className="text-xs text-fg-subtle">
              Showing the first {MAX_SHOWN} of {matches.length}. Type to narrow the list.
            </p>
          ) : null}
        </>
      )}
    </Card>
  );
}
