import { Check, Circle, CircleSlash, Minus, Moon, Timer } from "lucide-react";
import type { ReactNode } from "react";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import type { ApiResource } from "@/lib/api/use-resource";
import { cn } from "@/lib/cn";
import { buildWeekOverview } from "@/lib/dashboard/overview";
import type { ActiveProgramme, WeekDayStatus, WeekSessions } from "@/lib/dashboard/overview";
import { formatCalendarDateWithYear } from "@/lib/format";
import type { CurrentWeek } from "@/lib/week";
import type { StreakResponse } from "@/types/analytics";

const statusMeta: Record<WeekDayStatus, { text: string; textClass: string; icon: ReactNode }> = {
  completed: { text: "Completed", textClass: "text-accent", icon: <Check className="size-4 text-accent" aria-hidden="true" /> },
  "in-progress": { text: "In progress", textClass: "text-warning", icon: <Timer className="size-4 text-warning" aria-hidden="true" /> },
  abandoned: { text: "Abandoned", textClass: "text-fg-subtle", icon: <CircleSlash className="size-4 text-fg-subtle" aria-hidden="true" /> },
  scheduled: { text: "Scheduled", textClass: "text-fg-muted", icon: <Circle className="size-4 text-fg-subtle" aria-hidden="true" /> },
  rest: { text: "Rest day", textClass: "text-fg-subtle", icon: <Moon className="size-4 text-fg-subtle" aria-hidden="true" /> },
  unscheduled: { text: "No programme", textClass: "text-fg-subtle", icon: <Minus className="size-4 text-fg-subtle" aria-hidden="true" /> },
  "plan-unknown": { text: "Unavailable", textClass: "text-fg-subtle", icon: <Minus className="size-4 text-fg-subtle" aria-hidden="true" /> },
  "no-session": { text: "No session", textClass: "text-fg-subtle", icon: <Minus className="size-4 text-fg-subtle" aria-hidden="true" /> },
  "before-tracking": { text: "Before tracking", textClass: "text-fg-subtle", icon: <Minus className="size-4 text-fg-subtle" aria-hidden="true" /> },
};

function Shell({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <Card aria-labelledby="week-heading" className="animate-fade-up [animation-delay:120ms]">
      <CardHeader id="week-heading" title="This week" action={action} />
      {children}
    </Card>
  );
}

function Skeleton() {
  return (
    <Card aria-labelledby="week-heading" className="animate-fade-up">
      <CardHeader id="week-heading" title="This week" />
      <div role="status" aria-label="Loading this week" aria-busy="true" className="flex flex-col gap-2">
        {Array.from({ length: 7 }, (_, i) => (
          <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" aria-hidden="true" />
        ))}
      </div>
    </Card>
  );
}

interface WeeklyOverviewProps {
  programme: ApiResource<ActiveProgramme | null>;
  sessions: ApiResource<WeekSessions>;
  streak: ApiResource<StreakResponse>;
  /** Null when the user's timezone could not be read. */
  week: CurrentWeek | null;
}

/**
 * Monday to Sunday in the user's timezone, from the session history. Planned days come from the
 * CURRENT programme only (past schedules are not available), so past days are never "missed".
 */
export function WeeklyOverview({ programme, sessions, streak, week }: WeeklyOverviewProps) {
  if (!week) {
    return (
      <Shell>
        <ErrorState compact title="Could not work out this week" error={new Error("timezone")} onRetry={() => window.location.reload()} />
      </Shell>
    );
  }
  if (sessions.status === "error") {
    return (
      <Shell>
        <ErrorState compact title="Could not load this week" error={sessions.error} onRetry={sessions.retry} />
      </Shell>
    );
  }
  if (sessions.status === "loading" || programme.status === "loading" || streak.status === "loading") {
    // A failed programme or streak is shown below; only a pending one waits here.
    return <Skeleton />;
  }

  // A failed streak only means the tracking start date is unknown, so nothing is called "before" it.
  const trackingSince = streak.status === "success" ? streak.data.tracking_since : undefined;
  // undefined = the programme failed to load (unknown); null = there really is no active programme.
  const schedule = programme.status === "success" ? (programme.data?.rows ?? null) : undefined;
  const overview = buildWeekOverview({ schedule, sessions: sessions.data.sessions, week, trackingSince });

  const hasProgramme = schedule !== null && schedule !== undefined;
  let note = "Planned days follow your current programme.";
  if (schedule === null) note = "No active programme, so no days are planned.";
  if (schedule === undefined) note = "Planned days are unavailable until the programme loads.";
  if (overview.beforeTracking && trackingSince) note = `Tracking starts on ${formatCalendarDateWithYear(trackingSince)}.`;

  return (
    <Shell
      action={
        <span className="text-xs text-fg-subtle">
          {overview.completedSessions} completed
          {hasProgramme ? ` · ${overview.scheduledDays} planned` : ""}
        </span>
      }
    >
      {programme.status === "error" ? (
        <div className="mb-3">
          <ErrorState compact title="Could not load planned days" error={programme.error} onRetry={programme.retry} />
        </div>
      ) : null}
      <ul className="flex flex-col">
        {overview.days.map((day) => {
          const meta = statusMeta[day.status];
          return (
            <li
              key={day.date}
              aria-current={day.isToday ? "date" : undefined}
              className={cn("flex min-h-11 items-center gap-3 rounded-control px-2.5", day.isToday && "bg-surface-raised")}
            >
              <span className="w-9 shrink-0 text-sm font-medium text-fg-muted">{day.label}</span>
              <span className={cn("min-w-0 flex-1 truncate text-sm", day.name ? "text-fg" : "text-fg-subtle")}>
                {day.name ?? ""}
              </span>
              <span className={cn("flex shrink-0 items-center gap-1.5 text-xs", meta.textClass)}>
                {meta.icon}
                {day.completedSessions > 1 ? `${meta.text} ×${day.completedSessions}` : meta.text}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-xs text-fg-subtle">{note}</p>
    </Shell>
  );
}
