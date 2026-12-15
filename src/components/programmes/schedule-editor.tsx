"use client";

import { ArrowDown, ArrowUp, Moon, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ExercisePicker } from "@/components/workout/exercise-picker";
import { replaceSchedule } from "@/lib/api/programmes";
import { useAuth } from "@/lib/auth/auth-context";
import {
  MAX_EXERCISES_PER_DAY,
  addExercise,
  addExerciseId,
  addTrainingDay,
  dayNameId,
  draftFromSchedule,
  exerciseFieldId,
  firstInvalidId,
  isDirty,
  moveButtonId,
  moveExercise,
  removeExercise,
  removeTrainingDay,
  setDayName,
  setExerciseField,
  validateWeek,
} from "@/lib/programmes/editor";
import type { DayErrors, DraftExercise, DraftWeek, ExerciseErrors, ExerciseField } from "@/lib/programmes/editor";
import { performProgrammeAction } from "@/lib/programmes/perform";
import { WEEKDAY_NAMES } from "@/lib/week";
import { createLock } from "@/lib/workout/lock";
import type { ExerciseResponse } from "@/types/workouts";
import { useUnsavedChangesGuard } from "./use-unsaved-guard";

const addDayButtonId = (weekday: number) => `day-${weekday}-add-day`;

interface FieldProps {
  id: string;
  label: string;
  value: string;
  error?: string;
  inputMode: "numeric" | "decimal";
  placeholder?: string;
  onChange: (value: string) => void;
}

function Field({ id, label, value, error, inputMode, placeholder, onChange }: FieldProps) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-fg-muted">
        {label}
      </label>
      <input
        id={id}
        type="text"
        inputMode={inputMode}
        autoComplete="off"
        value={value}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(event) => onChange(event.target.value)}
        className="block min-h-11 w-full scroll-mb-40 rounded-control border border-border-strong bg-surface px-3 text-base text-fg tabular-nums placeholder:text-fg-subtle aria-invalid:border-danger"
      />
      {error ? (
        <p id={`${id}-error`} className="mt-1 text-xs text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

interface ExerciseRowProps {
  row: DraftExercise;
  index: number;
  count: number;
  errors: ExerciseErrors | undefined;
  onField: (field: ExerciseField, value: string) => void;
  onMove: (direction: -1 | 1) => void;
  onRemove: () => void;
}

function ExerciseRow({ row, index, count, errors, onField, onMove, onRemove }: ExerciseRowProps) {
  return (
    <li className="rounded-control border border-border bg-surface-raised p-3">
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 break-words pt-2 text-sm font-medium">
          <span className="mr-2 tabular-nums text-fg-subtle">{index + 1}.</span>
          {row.name}
        </p>
        <div className="flex shrink-0 gap-1">
          <Button
            id={moveButtonId(row.key, -1)}
            size="sm"
            variant="secondary"
            className="w-10 px-0"
            disabled={index === 0}
            aria-label={`Move ${row.name} up`}
            onClick={() => onMove(-1)}
          >
            <ArrowUp className="size-4" aria-hidden="true" />
          </Button>
          <Button
            id={moveButtonId(row.key, 1)}
            size="sm"
            variant="secondary"
            className="w-10 px-0"
            disabled={index === count - 1}
            aria-label={`Move ${row.name} down`}
            onClick={() => onMove(1)}
          >
            <ArrowDown className="size-4" aria-hidden="true" />
          </Button>
          <Button size="sm" variant="danger" className="w-10 px-0" aria-label={`Remove ${row.name}`} onClick={onRemove}>
            <Trash2 className="size-4" aria-hidden="true" />
          </Button>
        </div>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field id={exerciseFieldId(row.key, "sets")} label="Sets" inputMode="numeric" value={row.sets} error={errors?.sets} onChange={(v) => onField("sets", v)} />
        <Field id={exerciseFieldId(row.key, "reps")} label="Reps" inputMode="numeric" value={row.reps} error={errors?.reps} onChange={(v) => onField("reps", v)} />
        <Field
          id={exerciseFieldId(row.key, "weight")}
          label="Weight (kg)"
          inputMode="decimal"
          placeholder="Optional"
          value={row.weight}
          error={errors?.weight}
          onChange={(v) => onField("weight", v)}
        />
        <Field
          id={exerciseFieldId(row.key, "rest")}
          label="Rest (s)"
          inputMode="numeric"
          placeholder="Optional"
          value={row.rest}
          error={errors?.rest}
          onChange={(v) => onField("rest", v)}
        />
      </div>
    </li>
  );
}

type Confirm = { kind: "discard" } | { kind: "remove-day"; weekday: number } | null;

interface ScheduleEditorProps {
  programmeId: number;
  /** The saved schedule to start from. Read once, when the editor mounts. */
  initialWeek: DraftWeek;
  /** Told whether there are unsaved changes, whenever that changes (and false when the editor goes away). */
  onDirtyChange: (dirty: boolean) => void;
  /** After a failure that shows the programme changed elsewhere (archived, deleted): re-read it. The
   *  editor may be replaced by the result, so the failure's message is handed over to stay visible. */
  onStale: (message: string) => void;
}

/**
 * Edits a programme's whole week: Monday to Sunday, each a rest day or a training day with ordered
 * exercises and their targets. Saving sends the complete schedule (PUT replaces it), so nothing is
 * sent until everything on screen is valid. A failed save keeps every edit.
 */
export function ScheduleEditor({ programmeId, initialWeek, onDirtyChange, onStale }: ScheduleEditorProps) {
  const { refreshAuth } = useAuth();
  const id = useId();
  const [lock] = useState(createLock);
  const [baseline, setBaseline] = useState(initialWeek);
  const [week, setWeek] = useState(initialWeek);
  const [showErrors, setShowErrors] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [pickerDay, setPickerDay] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [announcement, setAnnouncement] = useState("");
  // The control to give keyboard focus back to after the screen changed under it. Looked up after
  // the render, because the control may not exist until then.
  const focusId = useRef<string | null>(null);
  useEffect(() => {
    if (focusId.current) {
      document.getElementById(focusId.current)?.focus();
      focusId.current = null;
    }
  });

  const dirty = isDirty(week, baseline);
  const guard = useUnsavedChangesGuard(dirty);
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange(false), [onDirtyChange]);

  const validation = useMemo(() => validateWeek(week), [week]);
  const errors = showErrors && !validation.ok ? validation.errors : null;

  const edit = useCallback((next: DraftWeek) => {
    setWeek(next);
    setNotice(null);
  }, []);

  async function save() {
    if (lock.busy || saving) return; // a second press while the request runs does nothing
    if (!validation.ok) {
      setShowErrors(true);
      setNotice(null);
      // Not through focusId: when the errors are already showing, nothing re-renders to apply it.
      const target = firstInvalidId(week, validation.errors);
      requestAnimationFrame(() => (target ? document.getElementById(target)?.focus() : undefined));
      return;
    }
    setShowErrors(false);
    setSaving(true);
    setNotice(null);
    const sent = week;
    try {
      const outcome = await performProgrammeAction(lock, "save-schedule", () => replaceSchedule(programmeId, validation.request));
      if (outcome.kind === "done") {
        // What the server now holds is the truth: it becomes the saved state. The draft follows it
        // too, unless the user kept typing while the request ran: those edits stay (and stay unsaved).
        const next = draftFromSchedule(outcome.value.days);
        setBaseline(next);
        setWeek((current) => (current === sent ? next : current));
        setNotice({ tone: "success", text: "Schedule saved." });
      } else if (outcome.kind === "failed") {
        setNotice({ tone: "error", text: outcome.failure.message }); // every edit stays on screen
        if (outcome.failure.unauthorized) await refreshAuth();
        if (outcome.failure.resync) onStale(outcome.failure.message);
      }
    } finally {
      setSaving(false);
    }
  }

  const removeDay = (weekday: number) => {
    focusId.current = addDayButtonId(weekday);
    setAnnouncement(`${WEEKDAY_NAMES[weekday]} is now a rest day.`);
    edit(removeTrainingDay(week, weekday));
  };

  const pickExercise = (weekday: number, exercise: ExerciseResponse) => {
    const next = addExercise(week, weekday, exercise);
    const added = next[weekday]!.exercises.at(-1)!;
    focusId.current = exerciseFieldId(added.key, "sets");
    setAnnouncement(`${exercise.name} added to ${WEEKDAY_NAMES[weekday]}.`);
    setPickerDay(null);
    edit(next);
    return Promise.resolve(true);
  };

  const move = (weekday: number, row: DraftExercise, direction: -1 | 1) => {
    const exercises = week[weekday]!.exercises;
    const from = exercises.findIndex((e) => e.key === row.key);
    const to = from + direction;
    // A button that becomes disabled at the end of the list can't keep focus: use its partner.
    const atEnd = to === 0 || to === exercises.length - 1;
    focusId.current = moveButtonId(row.key, atEnd ? ((direction * -1) as -1 | 1) : direction);
    setAnnouncement(`${row.name} moved to position ${to + 1} of ${exercises.length}.`);
    edit(moveExercise(week, weekday, row.key, direction));
  };

  const removeRow = (weekday: number, row: DraftExercise) => {
    focusId.current = addExerciseId(weekday);
    setAnnouncement(`${row.name} removed from ${WEEKDAY_NAMES[weekday]}.`);
    edit(removeExercise(week, weekday, row.key));
  };

  function renderDay(weekday: number) {
    const day = week[weekday];
    const weekdayName = WEEKDAY_NAMES[weekday];
    const dayErrors: DayErrors | undefined = errors?.days[weekday];
    if (day === null) {
      return (
        <li key={weekday} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3 first:pt-0 last:pb-0">
          <div className="min-w-0">
            <h3 className="text-sm font-medium">{weekdayName}</h3>
            <p className="flex items-center gap-1.5 text-sm text-fg-subtle">
              <Moon className="size-4" aria-hidden="true" />
              Rest day
            </p>
          </div>
          <Button
            id={addDayButtonId(weekday)}
            size="sm"
            variant="secondary"
            aria-label={`Add a training day on ${weekdayName}`}
            onClick={() => {
              focusId.current = dayNameId(weekday);
              setAnnouncement(`${weekdayName} is now a training day.`);
              edit(addTrainingDay(week, weekday));
            }}
          >
            <Plus className="size-4" aria-hidden="true" />
            Add training day
          </Button>
        </li>
      );
    }

    const counts = new Map<number, number>();
    for (const row of day.exercises) counts.set(row.exerciseId, (counts.get(row.exerciseId) ?? 0) + 1);
    const full = day.exercises.length >= MAX_EXERCISES_PER_DAY;
    return (
      <li key={weekday} className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-medium">{weekdayName}</h3>
          <Button
            size="sm"
            variant="secondary"
            aria-label={`Make ${weekdayName} a rest day`}
            onClick={() => (day.exercises.length > 0 ? setConfirm({ kind: "remove-day", weekday }) : removeDay(weekday))}
          >
            <Moon className="size-4" aria-hidden="true" />
            Rest day
          </Button>
        </div>
        <div>
          <label htmlFor={dayNameId(weekday)} className="mb-1 block text-xs font-medium text-fg-muted">
            Day name
          </label>
          <input
            id={dayNameId(weekday)}
            type="text"
            autoComplete="off"
            value={day.name}
            aria-invalid={dayErrors?.name ? true : undefined}
            aria-describedby={dayErrors?.name ? `${dayNameId(weekday)}-error` : undefined}
            onChange={(event) => edit(setDayName(week, weekday, event.target.value))}
            className="block min-h-11 w-full scroll-mb-40 rounded-control border border-border-strong bg-surface-raised px-3 text-base text-fg aria-invalid:border-danger"
          />
          {dayErrors?.name ? (
            <p id={`${dayNameId(weekday)}-error`} className="mt-1 text-xs text-danger">
              {dayErrors.name}
            </p>
          ) : null}
        </div>

        {day.exercises.length > 0 ? (
          <ol aria-label={`Exercises on ${weekdayName}`} className="flex flex-col gap-2">
            {day.exercises.map((row, index) => (
              <ExerciseRow
                key={row.key}
                row={row}
                index={index}
                count={day.exercises.length}
                errors={dayErrors?.items[row.key]}
                onField={(field, value) => edit(setExerciseField(week, weekday, row.key, field, value))}
                onMove={(direction) => move(weekday, row, direction)}
                onRemove={() => removeRow(weekday, row)}
              />
            ))}
          </ol>
        ) : (
          <p className="text-sm text-fg-subtle">No exercises yet.</p>
        )}
        {dayErrors?.exercises ? <p className="text-xs text-danger">{dayErrors.exercises}</p> : null}

        {pickerDay === weekday ? (
          <ExercisePicker
            open
            busy={false}
            inWorkout={counts}
            title={`Add an exercise to ${weekdayName}`}
            alreadyLabel="already on this day"
            onPick={(exercise) => pickExercise(weekday, exercise)}
            onClose={() => {
              focusId.current = addExerciseId(weekday);
              setPickerDay(null);
            }}
          />
        ) : (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Button
              id={addExerciseId(weekday)}
              size="sm"
              variant="secondary"
              aria-disabled={full || undefined}
              aria-expanded={false}
              onClick={() => !full && setPickerDay(weekday)}
            >
              <Plus className="size-4" aria-hidden="true" />
              Add exercise
            </Button>
            {full ? <span className="text-xs text-fg-subtle">A day holds at most {MAX_EXERCISES_PER_DAY} exercises.</span> : null}
          </div>
        )}
      </li>
    );
  }

  return (
    <Card aria-labelledby={`${id}-heading`}>
      <CardHeader id={`${id}-heading`} title="Weekly schedule" action={dirty ? <Badge tone="warning">Unsaved changes</Badge> : null} />
      <p className="mb-4 text-sm text-fg-muted">
        Make a day a training day and add its exercises, in the order you will do them. Days you leave as rest days stay empty. Nothing is saved until you press Save schedule.
      </p>
      <p role="status" aria-live="polite" className="sr-only">
        {announcement}
      </p>
      <ul className="divide-y divide-border">{WEEKDAY_NAMES.map((_, weekday) => renderDay(weekday))}</ul>

      <div className="sticky bottom-[calc(var(--spacing-bottom-nav)+env(safe-area-inset-bottom))] z-10 -mx-4 mt-5 flex flex-col gap-3 border-t border-border bg-surface px-4 pt-3 pb-3 sm:-mx-5 sm:px-5 lg:bottom-0">
        {errors ? (
          <p role="alert" className="rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
            {errors.count === 1 ? "1 thing needs fixing" : `${errors.count} things need fixing`} before this can be saved. The first one is highlighted.
          </p>
        ) : null}
        {notice ? (
          <p
            role={notice.tone === "error" ? "alert" : "status"}
            className={
              notice.tone === "error"
                ? "rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger"
                : "rounded-control bg-accent-soft px-3.5 py-3 text-sm text-accent"
            }
          >
            {notice.text}
          </p>
        ) : null}
        <div className="flex gap-2 sm:justify-end">
          <Button
            variant="secondary"
            className="flex-1 px-3 text-sm sm:flex-none sm:px-5 sm:text-base"
            aria-disabled={!dirty || saving || undefined}
            onClick={() => dirty && !saving && setConfirm({ kind: "discard" })}
          >
            Discard changes
          </Button>
          <Button className="flex-1 px-3 text-sm sm:flex-none sm:px-5 sm:text-base" aria-disabled={!dirty || saving || undefined} onClick={() => dirty && void save()}>
            {saving ? "Saving…" : "Save schedule"}
          </Button>
        </div>
      </div>

      {confirm?.kind === "discard" ? (
        <ConfirmDialog
          title="Discard your changes?"
          confirmLabel="Discard changes"
          tone="danger"
          onConfirm={() => {
            setWeek(baseline);
            setShowErrors(false);
            setPickerDay(null);
            setNotice(null);
            setConfirm(null);
          }}
          onCancel={() => setConfirm(null)}
        >
          <p>The schedule goes back to how it was when you last saved it. This can&rsquo;t be undone.</p>
        </ConfirmDialog>
      ) : null}
      {confirm?.kind === "remove-day" ? (
        <ConfirmDialog
          title={`Make ${WEEKDAY_NAMES[confirm.weekday]} a rest day?`}
          confirmLabel="Make rest day"
          tone="danger"
          onConfirm={() => {
            removeDay(confirm.weekday);
            setConfirm(null);
          }}
          onCancel={() => setConfirm(null)}
        >
          <p>This day&rsquo;s exercises are removed from the schedule you are editing. It isn&rsquo;t saved until you press Save schedule.</p>
        </ConfirmDialog>
      ) : null}
      {guard.pending !== null ? (
        <ConfirmDialog
          title="Leave without saving?"
          confirmLabel="Leave and discard"
          cancelLabel="Keep editing"
          tone="danger"
          onConfirm={() => {
            guard.leave();
            // The router keeps this page alive while it is hidden: reset it, so it is not still
            // dirty (and does not push another history entry) if it is shown again.
            setWeek(baseline);
            setShowErrors(false);
            setPickerDay(null);
            setNotice(null);
          }}
          onCancel={guard.stay}
        >
          <p>You have changes to this schedule that are not saved. If you leave now, they are lost.</p>
        </ConfirmDialog>
      ) : null}
    </Card>
  );
}
