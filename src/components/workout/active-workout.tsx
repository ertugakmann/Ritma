"use client";

import { CheckCircle2, ClipboardList, Plus, Timer } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ButtonLink } from "@/components/ui/button-link";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { PageHeading } from "@/components/ui/page-heading";
import {
  abandonSession,
  addSessionExercise,
  endSession,
  getCurrentSession,
  getSession,
  removeSessionExercise,
  replaceExerciseSets,
  setSessionExerciseCompleted,
} from "@/lib/api/sessions";
import { ApiError } from "@/lib/api/client";
import { useApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { createLock } from "@/lib/workout/lock";
import { describeMutationError, endedHeading } from "@/lib/workout/messages";
import {
  countCompletedExercises,
  countSets,
  elapsedSeconds,
  formatClock,
  sortedExercises,
  withEntryAdded,
  withEntryRemoved,
  withEntryReplaced,
} from "@/lib/workout/session-state";
import type { ExerciseResponse, SessionExerciseResponse, SessionSetInput, SessionStatus, WorkoutSessionResponse } from "@/types/workouts";
import { ExerciseCard } from "./exercise-card";
import { ExercisePicker } from "./exercise-picker";

// Module-level, so the reference is stable and the request is made once per visit.
const loadCurrent = (signal: AbortSignal) => getCurrentSession({ signal });

const MANUAL_TITLE = "Unscheduled workout";

function Skeleton() {
  return (
    <div role="status" aria-label="Loading your workout" className="flex flex-col gap-4">
      <div className="h-24 animate-pulse-soft rounded-card bg-surface" />
      <div className="h-64 animate-pulse-soft rounded-card bg-surface" />
    </div>
  );
}

function NoActiveWorkout({ heading = "No workout in progress" }: { heading?: string }) {
  return (
    <EmptyState
      icon={<ClipboardList className="size-5" aria-hidden="true" />}
      title={heading}
      description="Start one from your programme, or begin an unscheduled workout."
    />
  );
}

/** The screen for the active workout. It re-reads the current session on every visit and refresh. */
export function ActiveWorkout() {
  const resource = useApiResource(loadCurrent);

  if (resource.status === "loading") return <Skeleton />;
  if (resource.status === "error") {
    return (
      <Card aria-labelledby="active-error-heading">
        <CardHeader id="active-error-heading" title="Your workout" />
        <ErrorState title="Could not load your workout" error={resource.error} onRetry={resource.retry} />
      </Card>
    );
  }
  if (resource.data === null) {
    return (
      <>
        <PageHeading title="Workout" />
        <Card aria-label="No workout in progress" className="flex flex-col gap-4">
          <NoActiveWorkout />
          <ButtonLink href="/workout/start" className="w-full sm:w-auto sm:self-center">
            Start a workout
          </ButtonLink>
        </Card>
      </>
    );
  }
  return <WorkoutSession initial={resource.data} />;
}

type Phase = "active" | "finished" | "gone";

function WorkoutSession({ initial }: { initial: WorkoutSessionResponse }) {
  const router = useRouter();
  const { refreshAuth } = useAuth();
  const [lock] = useState(createLock);
  const [session, setSession] = useState(initial);
  const [fetchedAt, setFetchedAt] = useState(() => Date.now());
  const [phase, setPhase] = useState<Phase>("active");
  /** How the session ended, when the server said so (it can end in another tab or on another device). */
  const [endedAs, setEndedAs] = useState<SessionStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerMounted, setPickerMounted] = useState(false);
  const [confirming, setConfirming] = useState<"finish" | "abandon" | null>(null);
  const [now, setNow] = useState(() => Date.now());
  // The control to give keyboard focus back to once a picker or confirmation closes. It is looked
  // up after the render, because the control may not be on screen while the panel is open.
  const returnFocusTo = useRef<string | null>(null);
  useEffect(() => {
    if (returnFocusTo.current) {
      document.getElementById(returnFocusTo.current)?.focus();
      returnFocusTo.current = null;
    }
  });
  const closePicker = () => {
    returnFocusTo.current = "add-exercise-button";
    setPickerOpen(false);
  };
  const closeConfirm = () => {
    returnFocusTo.current = confirming === "abandon" ? "abandon-workout-button" : "finish-workout-button";
    setConfirming(null);
  };

  useEffect(() => {
    if (phase !== "active") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [phase]);

  /** Re-reads the session from the server after a failure that may have left the screen stale. */
  async function resync() {
    try {
      const current = await getCurrentSession();
      if (current === null || current.id !== session.id) {
        setPhase("gone");
        try {
          setEndedAs((await getSession(session.id)).status);
        } catch {
          // Unknown how it ended: the screen then says only that it has ended.
        }
      } else {
        setSession(current);
        setFetchedAt(Date.now());
      }
    } catch {
      // Could not refresh either: keep what is on screen (the notice already explains the failure).
    }
  }

  /**
   * Runs one change at a time. Resolves true only when the backend confirmed it; on failure the
   * session on screen is left as it was and a notice explains why.
   */
  async function act(change: () => Promise<void>): Promise<boolean> {
    if (lock.busy) return false;
    setBusy(true);
    setNotice(null);
    try {
      const ok = await lock.run(async () => {
        try {
          await change();
          return true;
        } catch (error) {
          const failure = describeMutationError(error);
          setNotice(failure.message);
          if (failure.ended) setConfirming(null);
          if (failure.resync) await resync();
          else if (error instanceof ApiError && error.status === 401) await refreshAuth();
          return false;
        }
      });
      return ok === true;
    } finally {
      setBusy(false);
    }
  }

  const exercises = sortedExercises(session.exercises);
  const inWorkout = useMemo(() => {
    const counts = new Map<number, number>();
    for (const entry of session.exercises) {
      if (entry.exercise_id !== null) counts.set(entry.exercise_id, (counts.get(entry.exercise_id) ?? 0) + 1);
    }
    return counts;
  }, [session.exercises]);

  const toggle = (entry: SessionExerciseResponse) =>
    act(async () => {
      const updated = await setSessionExerciseCompleted(session.id, entry.id, !entry.completed);
      setSession((s) => withEntryReplaced(s, updated));
    });

  const saveSets = (entry: SessionExerciseResponse, sets: SessionSetInput[]) =>
    act(async () => {
      const updated = await replaceExerciseSets(session.id, entry.id, sets);
      setSession((s) => withEntryReplaced(s, updated));
    });

  const removeEntry = (entry: SessionExerciseResponse) =>
    act(async () => {
      await removeSessionExercise(session.id, entry.id);
      returnFocusTo.current = "add-exercise-button"; // the removed card's buttons are gone
      setSession((s) => withEntryRemoved(s, entry.id));
    });

  const addExercise = async (exercise: ExerciseResponse) => {
    const added = await act(async () => {
      const entry = await addSessionExercise(session.id, exercise.id);
      setSession((s) => withEntryAdded(s, entry));
    });
    if (added) closePicker();
    return added;
  };

  const finish = () =>
    act(async () => {
      const ended = await endSession(session.id);
      setSession(ended);
      setConfirming(null);
      setPhase("finished");
    });

  const abandon = () =>
    act(async () => {
      await abandonSession(session.id);
      router.push("/");
    });

  if (phase === "gone") {
    return (
      <>
        <PageHeading title="Workout" />
        <Card aria-label="Workout ended" className="flex flex-col gap-4">
          <NoActiveWorkout heading={endedHeading(endedAs)} />
          <div className="flex flex-col gap-2 sm:flex-row sm:justify-center">
            <ButtonLink href="/" variant="secondary">
              Back to today
            </ButtonLink>
            <ButtonLink href="/workout/start">Start a workout</ButtonLink>
          </div>
        </Card>
      </>
    );
  }

  if (phase === "finished") {
    const sets = countSets(session);
    return (
      <>
        <PageHeading title="Workout complete" badge={<Badge tone="accent">Completed</Badge>} />
        <Card aria-label="Workout summary" className="flex flex-col gap-4">
          <CheckCircle2 className="size-6 text-accent" aria-hidden="true" />
          <div>
            <p className="break-words text-xl font-semibold tracking-tight">{session.title ?? MANUAL_TITLE}</p>
            <p className="mt-1 text-sm text-fg-muted">
              {formatClock(session.duration_seconds)} · {session.exercises.length} {session.exercises.length === 1 ? "exercise" : "exercises"} ·{" "}
              {sets} {sets === 1 ? "set" : "sets"} recorded
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <ButtonLink href="/">Back to today</ButtonLink>
            <ButtonLink href="/progress" variant="secondary">
              See your progress
            </ButtonLink>
          </div>
        </Card>
      </>
    );
  }

  const sets = countSets(session);
  const doneCount = countCompletedExercises(session);
  return (
    <>
      <PageHeading title={session.title ?? MANUAL_TITLE} badge={<Badge tone="warning">In progress</Badge>} />
      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm text-fg-muted">
        <span role="timer" aria-label="Elapsed time" className="flex items-center gap-1.5 tabular-nums">
          <Timer className="size-4" aria-hidden="true" />
          {formatClock(elapsedSeconds(session.duration_seconds, fetchedAt, now))}
        </span>
        <span>
          {doneCount} of {session.exercises.length} {session.exercises.length === 1 ? "exercise" : "exercises"} done
        </span>
        <span>
          {sets} {sets === 1 ? "set" : "sets"} recorded
        </span>
      </div>

      {notice ? (
        <p role="alert" className="mb-4 rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
          {notice}
        </p>
      ) : null}

      <div className="flex flex-col gap-4">
        {exercises.length === 0 ? (
          <Card aria-label="No exercises yet">
            <EmptyState
              icon={<ClipboardList className="size-5" aria-hidden="true" />}
              title="No exercises yet"
              description="Add an exercise to start recording sets."
            />
          </Card>
        ) : (
          <ol className="flex flex-col gap-4">
            {exercises.map((entry) => (
              <li key={entry.id}>
                <ExerciseCard entry={entry} busy={busy} onToggle={toggle} onSaveSets={saveSets} onRemove={removeEntry} />
              </li>
            ))}
          </ol>
        )}

        {pickerMounted ? (
          <div hidden={!pickerOpen}>
            <ExercisePicker inWorkout={inWorkout} busy={busy} open={pickerOpen} onPick={addExercise} onClose={closePicker} />
          </div>
        ) : null}
        {!pickerOpen ? (
          <Button
            id="add-exercise-button"
            variant="secondary"
            aria-disabled={busy || undefined}
            onClick={() => {
              setPickerMounted(true);
              setPickerOpen(true);
            }}
          >
            <Plus className="size-5" aria-hidden="true" />
            Add exercise
          </Button>
        ) : null}

        <Card aria-labelledby="end-heading" className="flex flex-col gap-3">
          <CardHeader id="end-heading" title="Finish" />
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button id="finish-workout-button" aria-expanded={confirming === "finish"} aria-disabled={busy || undefined} onClick={() => setConfirming("finish")}>
              Finish workout
            </Button>
            <Button id="abandon-workout-button" variant="secondary" aria-expanded={confirming === "abandon"} aria-disabled={busy || undefined} onClick={() => setConfirming("abandon")}>
              Abandon workout
            </Button>
          </div>
          {confirming === "finish" ? (
            <div
              role="group"
              aria-label="Finish this workout?"
              className="flex flex-col gap-3 rounded-control border border-border-strong bg-surface-raised p-3"
              onKeyDown={(event) => {
                if (event.key === "Escape") closeConfirm();
              }}
            >
              <p className="text-sm">
                Finish this workout? It will be saved as completed
                {sets === 0 ? ", even though no sets are recorded" : ""}. You can&apos;t change it afterwards.
              </p>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Button aria-disabled={busy || undefined} onClick={() => void finish()}>
                  Confirm: finish workout
                </Button>
                <Button variant="secondary" autoFocus aria-disabled={busy || undefined} onClick={closeConfirm}>
                  Keep going
                </Button>
              </div>
            </div>
          ) : null}
          {confirming === "abandon" ? (
            <div
              role="group"
              aria-label="Abandon this workout?"
              className="flex flex-col gap-3 rounded-control border border-danger/40 bg-danger-soft p-3"
              onKeyDown={(event) => {
                if (event.key === "Escape") closeConfirm();
              }}
            >
              <p className="text-sm">
                Abandon this workout? It will <strong>not count as a completed workout</strong>. Anything you recorded is kept in your
                history, but you can&apos;t continue it.
              </p>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Button variant="danger" aria-disabled={busy || undefined} onClick={() => void abandon()}>
                  Confirm: abandon workout
                </Button>
                <Button variant="secondary" autoFocus aria-disabled={busy || undefined} onClick={closeConfirm}>
                  Keep going
                </Button>
              </div>
            </div>
          ) : null}
          <p className="text-xs text-fg-subtle">
            <Link href="/" className="underline underline-offset-2">
              Back to today
            </Link>{" "}
            leaves this workout running; you can resume it any time.
          </p>
        </Card>
      </div>
    </>
  );
}
