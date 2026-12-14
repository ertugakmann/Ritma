"use client";

import { Check, Pencil, Trash2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/cn";
import { formatWeightKg } from "@/lib/format";
import { MAX_SETS_PER_ENTRY } from "@/lib/api/sessions";
import { parseRepsInput, parseWeightInput, withSetAdded, withSetEdited, withSetRemoved } from "@/lib/workout/sets";
import type { SessionSetInput, SessionExerciseResponse, WorkoutSetResponse } from "@/types/workouts";

const inputClass =
  "block min-h-12 w-full rounded-control border bg-surface-raised px-3 text-base text-fg placeholder:text-fg-subtle disabled:opacity-60";

interface ExerciseCardProps {
  entry: SessionExerciseResponse;
  /** A change is in flight somewhere on the screen: every action waits. */
  busy: boolean;
  onToggle: (entry: SessionExerciseResponse) => Promise<boolean>;
  /** Sends the COMPLETE new sets list; resolves true only when the backend confirmed it. */
  onSaveSets: (entry: SessionExerciseResponse, sets: SessionSetInput[]) => Promise<boolean>;
  onRemove: (entry: SessionExerciseResponse) => Promise<boolean>;
}

function targetText(entry: SessionExerciseResponse): string | null {
  if (entry.target_sets === null && entry.target_reps === null && entry.target_weight === null) return null;
  const sets = entry.target_sets !== null && entry.target_reps !== null ? `${entry.target_sets} × ${entry.target_reps}` : null;
  const weight = entry.target_weight !== null ? formatWeightKg(entry.target_weight) : null;
  return [sets, weight].filter(Boolean).join(" · ") || null;
}

function describeSet(set: WorkoutSetResponse): string {
  const reps = `${set.reps} ${set.reps === 1 ? "rep" : "reps"}`;
  return set.weight === null ? `${reps} · no weight` : `${reps} · ${formatWeightKg(set.weight)}`;
}

/** The reps and weight inputs shared by "add a set" and "edit a set". */
function SetForm({
  label,
  initialReps,
  initialWeight,
  submitLabel,
  busy,
  onSubmit,
  onCancel,
}: {
  label: string;
  initialReps: string;
  initialWeight: string;
  submitLabel: string;
  busy: boolean;
  onSubmit: (set: SessionSetInput) => Promise<boolean>;
  onCancel?: () => void;
}) {
  const id = useId();
  const [reps, setReps] = useState(initialReps);
  const [weight, setWeight] = useState(initialWeight);
  const [errors, setErrors] = useState<{ reps?: string; weight?: string }>({});

  async function submit(event: FormEvent) {
    event.preventDefault();
    const parsedReps = parseRepsInput(reps);
    const parsedWeight = parseWeightInput(weight);
    const next = {
      reps: parsedReps.ok ? undefined : parsedReps.message,
      weight: parsedWeight.ok ? undefined : parsedWeight.message,
    };
    setErrors(next);
    if (!parsedReps.ok || !parsedWeight.ok) return;
    const saved = await onSubmit({ reps: parsedReps.value, weight: parsedWeight.value });
    if (saved && !onCancel) {
      // A new set: clear the form for the next one. (An edit closes itself.)
      setReps("");
      setWeight("");
    }
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label={label}
      className="flex flex-col gap-2"
      onKeyDown={(event) => {
        if (event.key === "Escape" && onCancel) onCancel();
      }}
    >
      <div className="grid grid-cols-2 gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <label htmlFor={`${id}-reps`} className="text-xs font-medium text-fg-muted">
            Reps
          </label>
          <input
            id={`${id}-reps`}
            autoFocus={Boolean(onCancel)}
            inputMode="numeric"
            autoComplete="off"
            value={reps}
            onChange={(e) => setReps(e.target.value)}
            aria-invalid={errors.reps ? true : undefined}
            aria-describedby={errors.reps ? `${id}-reps-error` : undefined}
            className={cn(inputClass, errors.reps ? "border-danger" : "border-border-strong")}
          />
        </div>
        <div className="flex min-w-0 flex-col gap-1">
          <label htmlFor={`${id}-weight`} className="text-xs font-medium text-fg-muted">
            Weight (kg, optional)
          </label>
          <input
            id={`${id}-weight`}
            inputMode="decimal"
            autoComplete="off"
            value={weight}
            onChange={(e) => setWeight(e.target.value)}
            aria-invalid={errors.weight ? true : undefined}
            aria-describedby={errors.weight ? `${id}-weight-error` : undefined}
            className={cn(inputClass, errors.weight ? "border-danger" : "border-border-strong")}
          />
        </div>
      </div>
      {errors.reps ? (
        <p id={`${id}-reps-error`} role="alert" className="text-sm text-danger">
          {errors.reps}
        </p>
      ) : null}
      {errors.weight ? (
        <p id={`${id}-weight-error`} role="alert" className="text-sm text-danger">
          {errors.weight}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" aria-disabled={busy || undefined}>
          {submitLabel}
        </Button>
        {onCancel ? (
          <Button size="sm" variant="secondary" onClick={onCancel} aria-disabled={busy || undefined}>
            Cancel
          </Button>
        ) : null}
      </div>
    </form>
  );
}

export function ExerciseCard({ entry, busy, onToggle, onSaveSets, onRemove }: ExerciseCardProps) {
  const [editing, setEditing] = useState<number | null>(null);
  const [confirmRemoveSet, setConfirmRemoveSet] = useState<number | null>(null);
  const [confirmRemoveExercise, setConfirmRemoveExercise] = useState(false);
  const uid = useId();
  // After a panel closes, its trigger is put back under the keyboard focus (the panel's own
  // buttons are gone by then, which would otherwise drop focus to the top of the page).
  const returnFocusTo = useRef<string | null>(null);
  useEffect(() => {
    if (returnFocusTo.current) {
      document.getElementById(returnFocusTo.current)?.focus();
      returnFocusTo.current = null;
    }
  });
  const closeSetPanel = (setNumber: number, trigger: "edit" | "remove") => {
    returnFocusTo.current = `${uid}-${trigger}-${setNumber}`;
    setEditing(null);
    setConfirmRemoveSet(null);
  };
  const closeRemoveExercise = () => {
    returnFocusTo.current = `${uid}-remove-exercise`;
    setConfirmRemoveExercise(false);
  };
  const target = targetText(entry);
  const full = entry.sets.length >= MAX_SETS_PER_ENTRY;

  return (
    <Card aria-label={entry.name} className={cn("flex flex-col gap-4", entry.completed && "border-accent/40")}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words text-lg font-semibold tracking-tight">{entry.name}</h3>
          {target ? <p className="text-sm text-fg-muted">Target {target}</p> : null}
          <p className="text-sm text-fg-subtle">
            {entry.sets.length} {entry.sets.length === 1 ? "set" : "sets"} recorded
            {entry.target_sets !== null ? ` of ${entry.target_sets}` : ""}
          </p>
        </div>
        <Button
          id={`${uid}-toggle`}
          size="sm"
          variant={entry.completed ? "primary" : "secondary"}
          aria-pressed={entry.completed}
          aria-disabled={busy || undefined}
          onClick={() => void onToggle(entry)}
          className="shrink-0"
        >
          <Check className="size-4" aria-hidden="true" />
          {entry.completed ? "Done" : "Mark done"}
        </Button>
      </div>

      {entry.sets.length > 0 ? (
        <ol className="divide-y divide-border rounded-control border border-border bg-surface">
          {entry.sets.map((set) => (
            <li key={set.set_number} className="px-3.5 py-2.5">
              {editing === set.set_number ? (
                <SetForm
                  label={`Edit set ${set.set_number} of ${entry.name}`}
                  initialReps={String(set.reps)}
                  initialWeight={set.weight ?? ""}
                  submitLabel="Save set"
                  busy={busy}
                  onCancel={() => closeSetPanel(set.set_number, "edit")}
                  onSubmit={async (edited) => {
                    const saved = await onSaveSets(entry, withSetEdited(entry.sets, set.set_number, edited));
                    if (saved) closeSetPanel(set.set_number, "edit");
                    return saved;
                  }}
                />
              ) : confirmRemoveSet === set.set_number ? (
                <div
                  role="group"
                  aria-label={`Remove set ${set.set_number}?`}
                  className="flex flex-col gap-2"
                  onKeyDown={(event) => {
                    if (event.key === "Escape") closeSetPanel(set.set_number, "remove");
                  }}
                >
                  <p className="text-sm">
                    Remove set {set.set_number} ({describeSet(set)})? The sets after it move up one number.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="danger"
                      aria-disabled={busy || undefined}
                      onClick={async () => {
                        const saved = await onSaveSets(entry, withSetRemoved(entry.sets, set.set_number));
                        if (saved) {
                          // The removed row's buttons are gone: keep the keyboard on this exercise.
                          returnFocusTo.current = `${uid}-toggle`;
                          setConfirmRemoveSet(null);
                        }
                      }}
                    >
                      Remove set
                    </Button>
                    <Button size="sm" variant="secondary" autoFocus onClick={() => closeSetPanel(set.set_number, "remove")} aria-disabled={busy || undefined}>
                      Keep it
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex items-center justify-between gap-2">
                  <p className="min-w-0 break-words text-sm tabular-nums">
                    <span className="text-fg-muted">Set {set.set_number}</span> · {describeSet(set)}
                  </p>
                  <div className="flex shrink-0 gap-1">
                    <Button
                      size="sm"
                      variant="secondary"
                      className="px-2.5"
                      id={`${uid}-edit-${set.set_number}`}
                      aria-label={`Edit set ${set.set_number} of ${entry.name}`}
                      aria-disabled={busy || undefined}
                      onClick={() => {
                        setEditing(set.set_number);
                        setConfirmRemoveSet(null);
                      }}
                    >
                      <Pencil className="size-4" aria-hidden="true" />
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      className="px-2.5"
                      id={`${uid}-remove-${set.set_number}`}
                      aria-label={`Remove set ${set.set_number} of ${entry.name}`}
                      aria-disabled={busy || undefined}
                      onClick={() => {
                        setConfirmRemoveSet(set.set_number);
                        setEditing(null);
                      }}
                    >
                      <Trash2 className="size-4" aria-hidden="true" />
                    </Button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-fg-subtle">No sets recorded yet.</p>
      )}

      {full ? (
        <p className="text-sm text-fg-muted">This exercise has the most sets allowed ({MAX_SETS_PER_ENTRY}).</p>
      ) : (
        <SetForm
          label={`Add set ${entry.sets.length + 1} to ${entry.name}`}
          initialReps=""
          initialWeight=""
          submitLabel={`Add set ${entry.sets.length + 1}`}
          busy={busy}
          onSubmit={(added) => onSaveSets(entry, withSetAdded(entry.sets, added))}
        />
      )}

      {confirmRemoveExercise ? (
        <div
          role="group"
          aria-label={`Remove ${entry.name}?`}
          className="flex flex-col gap-2 rounded-control bg-danger-soft p-3"
          onKeyDown={(event) => {
            if (event.key === "Escape") closeRemoveExercise();
          }}
        >
          <p className="text-sm">
            Remove {entry.name} from this workout?
            {entry.sets.length > 0 ? ` Its ${entry.sets.length} recorded ${entry.sets.length === 1 ? "set" : "sets"} will be deleted.` : ""}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="danger" aria-disabled={busy || undefined} onClick={() => void onRemove(entry)}>
              Remove exercise
            </Button>
            <Button size="sm" variant="secondary" autoFocus aria-disabled={busy || undefined} onClick={closeRemoveExercise}>
              Keep it
            </Button>
          </div>
        </div>
      ) : (
        <div>
          <Button id={`${uid}-remove-exercise`} size="sm" variant="secondary" aria-disabled={busy || undefined} onClick={() => setConfirmRemoveExercise(true)}>
            <Trash2 className="size-4" aria-hidden="true" />
            Remove exercise
          </Button>
        </div>
      )}
    </Card>
  );
}
