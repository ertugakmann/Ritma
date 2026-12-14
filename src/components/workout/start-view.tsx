"use client";

import { ArrowRight, ClipboardList, Moon, Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ButtonLink } from "@/components/ui/button-link";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { PageHeading } from "@/components/ui/page-heading";
import { getCurrentSession, startSession } from "@/lib/api/sessions";
import { useApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { loadActiveProgramme } from "@/lib/dashboard/load-programme";
import { startWorkout } from "@/lib/workout/start";
import { currentWeek } from "@/lib/week";

const loadCurrent = (signal: AbortSignal) => getCurrentSession({ signal });

function Skeleton({ label }: { label: string }) {
  return (
    <Card aria-label={label}>
      <div role="status" aria-label={label} className="flex flex-col gap-3">
        <div className="h-7 w-48 animate-pulse-soft rounded-md bg-surface-raised" aria-hidden="true" />
        <div className="h-12 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
      </div>
    </Card>
  );
}

/**
 * Where a workout begins. It first looks for a session that is already active and offers to
 * resume it, so a second one is never created; otherwise it starts today's programme day, any
 * other programme day, or an unscheduled (manual) workout. Nothing starts until a button is pressed.
 */
export function StartView() {
  const router = useRouter();
  const auth = useAuth();
  const current = useApiResource(loadCurrent);
  const programme = useApiResource(loadActiveProgramme);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const timeZone = auth.status === "authenticated" ? auth.user.timezone : null;
  const todayIndex = useMemo(() => {
    if (!timeZone) return null;
    try {
      return currentWeek(timeZone, new Date()).weekday;
    } catch {
      return null;
    }
  }, [timeZone]);

  async function start(programmeDayId: number | null) {
    if (starting) return; // a second tap while the first is running does nothing
    setStarting(true);
    setError(null);
    const result = await startWorkout((day) => startSession(day), programmeDayId);
    if (result.kind === "started" || result.kind === "resume") {
      router.push("/workout/active"); // stays "starting" until the page changes
      return;
    }
    setError(result.failure.message);
    setStarting(false);
  }

  if (current.status === "loading") {
    return (
      <>
        <PageHeading title="Start workout" />
        <Skeleton label="Checking for a workout in progress" />
      </>
    );
  }
  if (current.status === "error") {
    return (
      <>
        <PageHeading title="Start workout" />
        <Card aria-labelledby="start-error-heading">
          <CardHeader id="start-error-heading" title="Workout" />
          <ErrorState title="Could not check for a workout in progress" error={current.error} onRetry={current.retry} />
        </Card>
      </>
    );
  }

  if (current.data !== null) {
    return (
      <>
        <PageHeading title="Start workout" />
        <Card aria-labelledby="resume-heading" className="flex flex-col gap-4">
          <CardHeader id="resume-heading" title="Workout in progress" action={<Badge tone="warning">In progress</Badge>} />
          <p className="break-words text-xl font-semibold tracking-tight">{current.data.title ?? "Unscheduled workout"}</p>
          <p className="text-sm text-fg-muted">
            You already have a workout running, so a new one can&apos;t be started. Resume it, or finish or abandon it first.
          </p>
          <ButtonLink href="/workout/active" className="w-full sm:w-auto sm:self-start">
            Resume workout
            <ArrowRight className="size-5" aria-hidden="true" />
          </ButtonLink>
        </Card>
      </>
    );
  }

  const rows = programme.status === "success" ? (programme.data?.rows ?? null) : null;
  const trainingRows = rows?.filter((row) => row.day !== null) ?? [];
  const today = rows !== null && todayIndex !== null ? rows[todayIndex] : null;

  return (
    <>
      <PageHeading title="Start workout" />
      {error ? (
        <p role="alert" className="mb-4 rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex flex-col gap-4">
        {programme.status === "loading" ? (
          <Skeleton label="Loading your programme" />
        ) : programme.status === "error" ? (
          <Card aria-labelledby="programme-error-heading">
            <CardHeader id="programme-error-heading" title="Your programme" />
            <ErrorState compact title="Could not load your programme" error={programme.error} onRetry={programme.retry} />
          </Card>
        ) : programme.data === null ? (
          <Card aria-labelledby="no-programme-heading">
            <CardHeader id="no-programme-heading" title="Today's workout" />
            <EmptyState
              icon={<ClipboardList className="size-5" aria-hidden="true" />}
              title="No active programme"
              description="Activate a programme to start its scheduled workouts, or begin an unscheduled one below."
            />
          </Card>
        ) : (
          <>
            <Card aria-labelledby="today-start-heading" className="flex flex-col gap-4">
              <CardHeader id="today-start-heading" title="Today's workout" />
              {today?.day ? (
                <>
                  <div>
                    <p className="break-words text-2xl font-semibold tracking-tight">{today.day.name}</p>
                    <p className="text-sm text-fg-muted">
                      {today.day.exercises.length} {today.day.exercises.length === 1 ? "exercise" : "exercises"} · {programme.data.name}
                    </p>
                  </div>
                  <Button disabled={starting} onClick={() => void start(today.day!.id)} className="w-full sm:w-auto sm:self-start sm:min-w-56">
                    <Play className="size-5" aria-hidden="true" />
                    {starting ? "Starting…" : `Start ${today.day.name}`}
                  </Button>
                </>
              ) : (
                <EmptyState
                  icon={<Moon className="size-5" aria-hidden="true" />}
                  title="Rest day"
                  description={`Nothing is scheduled today in ${programme.data.name}. You can still start another day or an unscheduled workout.`}
                />
              )}
            </Card>

            {trainingRows.filter((row) => row.weekday !== todayIndex).length > 0 ? (
              <Card aria-labelledby="other-days-heading">
                <CardHeader id="other-days-heading" title="Other days in your programme" />
                <ul className="divide-y divide-border">
                  {trainingRows
                    .filter((row) => row.weekday !== todayIndex)
                    .map((row) => (
                      <li key={row.weekday} className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                        <div className="min-w-0">
                          <p className="break-words text-sm font-medium">{row.day!.name}</p>
                          <p className="text-xs text-fg-subtle">{row.weekdayName}</p>
                        </div>
                        <Button
                          size="sm"
                          variant="secondary"
                          className="shrink-0"
                          aria-label={`Start ${row.day!.name} (${row.weekdayName})`}
                          disabled={starting}
                          onClick={() => void start(row.day!.id)}
                        >
                          Start
                        </Button>
                      </li>
                    ))}
                </ul>
              </Card>
            ) : null}
          </>
        )}

        <Card aria-labelledby="manual-heading" className="flex flex-col gap-3">
          <CardHeader id="manual-heading" title="Unscheduled workout" />
          <p className="text-sm text-fg-muted">Start with no exercises and add your own as you go. It isn&apos;t tied to your programme.</p>
          <Button variant="secondary" disabled={starting} onClick={() => void start(null)} className="w-full sm:w-auto sm:self-start">
            {starting ? "Starting…" : "Start an unscheduled workout"}
          </Button>
        </Card>
      </div>
    </>
  );
}
