import { ClipboardList, ListChecks, Moon } from "lucide-react";
import type { ReactNode } from "react";
import { ArrowRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button-link";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import type { ApiResource } from "@/lib/api/use-resource";
import { buildTodayView } from "@/lib/dashboard/overview";
import type { ActiveProgramme, TodayStatus, TodayView, WeekSessions } from "@/lib/dashboard/overview";
import type { ScheduleDay } from "@/lib/programmes/schedule";
import type { CurrentWeek } from "@/lib/week";

const STATUS_BADGE: Record<TodayStatus, { label: string; tone: "accent" | "warning" | "neutral" }> = {
  scheduled: { label: "Scheduled", tone: "accent" },
  "in-progress": { label: "In progress", tone: "warning" },
  completed: { label: "Session completed", tone: "neutral" },
};

function Meta({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-center gap-1.5 text-sm text-fg-muted">
      {icon}
      {children}
    </li>
  );
}

function Shell({ children, action, raised = false }: { children: ReactNode; action?: ReactNode; raised?: boolean }) {
  return (
    <Card
      aria-labelledby="today-heading"
      className={raised ? "animate-fade-up border-border-strong bg-surface-raised/60 [animation-delay:60ms]" : "animate-fade-up"}
    >
      <CardHeader id="today-heading" title="Today's workout" action={action} />
      {children}
    </Card>
  );
}

function Skeleton() {
  return (
    <Card aria-labelledby="today-heading" className="animate-fade-up">
      <CardHeader id="today-heading" title="Today's workout" />
      <div role="status" aria-label="Loading today's workout" aria-busy="true">
        <div className="h-8 w-40 animate-pulse-soft rounded-md bg-surface-raised" aria-hidden="true" />
        <div className="mt-5 flex flex-col gap-3" aria-hidden="true">
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" />
          ))}
        </div>
      </div>
    </Card>
  );
}

function Notes({ view }: { view: TodayView }) {
  const lines: string[] = [];
  if (view.otherInProgress) {
    lines.push(`A workout is in progress: ${view.otherInProgress.title ?? "a session you started without a programme day"}.`);
  }
  if (view.completedToday > 0) {
    // History does not say which programme day a session was for, so claim no more than this.
    lines.push(
      `${view.completedToday === 1 ? "A session was" : `${view.completedToday} sessions were`} completed today. Your history does not show which workout ${view.completedToday === 1 ? "it was" : "they were"}.`,
    );
  }
  if (lines.length === 0) return null;
  return (
    <div className="mt-4 flex flex-col gap-1 text-sm text-fg-muted">
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </div>
  );
}

/**
 * The way into a workout. A session already running is resumed (the start page also checks, so a
 * second one is never created); otherwise it leads to the start page, which starts today's day.
 */
function WorkoutAction({ view, scheduled }: { view: TodayView | null; scheduled: boolean }) {
  const running = view !== null && (view.status === "in-progress" || view.otherInProgress !== null);
  if (running) {
    return (
      <ButtonLink href="/workout/active" className="mt-5 w-full sm:w-auto sm:min-w-56">
        Resume workout
        <ArrowRight className="size-5" aria-hidden="true" />
      </ButtonLink>
    );
  }
  return (
    <ButtonLink
      href="/workout/start"
      variant={scheduled ? "primary" : "secondary"}
      className="mt-5 w-full sm:w-auto sm:min-w-56"
    >
      {scheduled ? "Start workout" : "Start an unscheduled workout"}
      <ArrowRight className="size-5" aria-hidden="true" />
    </ButtonLink>
  );
}

function ExerciseList({ day }: { day: ScheduleDay }) {
  if (day.exercises.length === 0) {
    return <p className="mt-5 text-sm text-fg-subtle">No exercises planned.</p>;
  }
  return (
    <ol className="mt-5 divide-y divide-border rounded-control border border-border bg-surface">
      {day.exercises.map((exercise) => (
        <li key={exercise.id} className="flex items-baseline justify-between gap-3 px-3.5 py-3">
          <div className="min-w-0">
            <span className="break-words text-base">{exercise.name}</span>
            {exercise.rest ? <span className="block text-xs text-fg-subtle">Rest {exercise.rest}</span> : null}
          </div>
          <span className="shrink-0 text-right text-sm tabular-nums text-fg-muted">
            {exercise.sets}
            {exercise.weight ? ` · ${exercise.weight}` : ""}
          </span>
        </li>
      ))}
    </ol>
  );
}

interface TodaysWorkoutProps {
  programme: ApiResource<ActiveProgramme | null>;
  sessions: ApiResource<WeekSessions>;
  /** Null when the user's timezone could not be read. */
  week: CurrentWeek | null;
}

/**
 * Today's programme day, from the active programme, for today's date in the user's timezone.
 * The programme and the sessions load separately: sessions failing only drops the status badge.
 */
export function TodaysWorkout({ programme, sessions, week }: TodaysWorkoutProps) {
  if (!week) {
    return (
      <Shell>
        <ErrorState compact title="Could not work out today's date" error={new Error("timezone")} onRetry={() => window.location.reload()} />
      </Shell>
    );
  }
  if (programme.status === "loading") return <Skeleton />;
  if (programme.status === "error") {
    return (
      <Shell>
        <ErrorState compact title="Could not load today's workout" error={programme.error} onRetry={programme.retry} />
      </Shell>
    );
  }
  if (programme.data === null) {
    return (
      <Shell>
        <EmptyState
          icon={<ClipboardList className="size-5" aria-hidden="true" />}
          title="No active programme"
          description="Activate a programme to see what's scheduled for today."
        />
        <WorkoutAction view={null} scheduled={false} />
      </Shell>
    );
  }
  if (sessions.status === "loading") return <Skeleton />;

  const sessionsFailed = sessions.status === "error";
  const view = buildTodayView({
    schedule: programme.data.rows,
    week,
    current: sessions.status === "success" ? sessions.data.current : null,
    sessions: sessions.status === "success" ? sessions.data.sessions : [],
  });
  const retryBanner = sessionsFailed ? (
    <div className="mt-4">
      <ErrorState compact title="Could not check today's sessions" error={sessions.error} onRetry={sessions.retry} />
    </div>
  ) : null;
  const badge = sessionsFailed ? undefined : (
    <Badge tone={STATUS_BADGE[view.status].tone}>{STATUS_BADGE[view.status].label}</Badge>
  );

  if (!view.day) {
    return (
      <Shell action={badge && view.status !== "scheduled" ? badge : undefined}>
        <EmptyState
          icon={<Moon className="size-5" aria-hidden="true" />}
          title="Rest day"
          description={`Nothing is scheduled today in ${programme.data.name}. Recovery is part of the plan.`}
        />
        {sessionsFailed ? retryBanner : <Notes view={view} />}
        <WorkoutAction view={view} scheduled={false} />
      </Shell>
    );
  }

  const { day } = view;
  return (
    <Shell raised action={badge}>
      <p className="break-words text-2xl font-semibold tracking-tight">{day.name}</p>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
        <Meta icon={<ListChecks className="size-4" aria-hidden="true" />}>
          {day.exercises.length} {day.exercises.length === 1 ? "exercise" : "exercises"}
        </Meta>
      </ul>
      <ExerciseList day={day} />
      {sessionsFailed ? retryBanner : <Notes view={view} />}
      <WorkoutAction view={sessionsFailed ? null : view} scheduled />
    </Shell>
  );
}
