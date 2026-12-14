import type { WorkoutSessionResponse, WorkoutSessionSummaryResponse } from "../../types/workouts.ts";
import type { ScheduleDay, ScheduleRow } from "../programmes/schedule.ts";
import { WEEKDAY_SHORT_NAMES } from "../week.ts";
import type { CurrentWeek } from "../week.ts";

/**
 * Pure logic behind the dashboard's "Today's workout" and "This week" cards.
 *
 * Known approximation: the backend does not expose which programme day a past session was
 * planned for, nor what the schedule looked like in the past. So every "planned" fact here
 * comes from the CURRENT active programme, and a past day is never called "missed".
 */

/** The active programme's name and Monday-first schedule. A null resource value means none is active. */
export interface ActiveProgramme {
  name: string;
  rows: ScheduleRow[];
}

/** What the sessions request returns: the in-progress session and this week's history. */
export interface WeekSessions {
  current: WorkoutSessionResponse | null;
  sessions: WorkoutSessionSummaryResponse[];
}

// --- fetching the week's sessions -----------------------------------------------------------------

export interface HistoryPage {
  items: WorkoutSessionSummaryResponse[];
  next_before_started_at: string | null;
  next_before_id: number | null;
}

export type FetchHistoryPage = (
  before: { startedAt: string; id: number } | undefined,
) => Promise<HistoryPage>;

/** A safety bound: 10 pages of 100 sessions in a single week is not a real account. */
const MAX_PAGES = 10;

/**
 * Every session (any status) whose local date is on or after `weekStart`, newest first. The
 * history endpoint has no date filter, so this reads pages until one reaches back before the
 * week or the history ends. Throws if the bound is hit, rather than showing a partial week.
 */
export async function collectSessionsSince(
  fetchPage: FetchHistoryPage,
  weekStart: string,
): Promise<WorkoutSessionSummaryResponse[]> {
  const collected: WorkoutSessionSummaryResponse[] = [];
  let before: { startedAt: string; id: number } | undefined;
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const result = await fetchPage(before);
    collected.push(...result.items.filter((session) => session.local_date >= weekStart));
    const last = result.items[result.items.length - 1];
    const reachedBeforeWeek = last !== undefined && last.local_date < weekStart;
    if (reachedBeforeWeek || result.next_before_started_at === null || result.next_before_id === null) {
      return collected;
    }
    before = { startedAt: result.next_before_started_at, id: result.next_before_id };
  }
  throw new RangeError("Too many sessions to read this week's history");
}

// --- shared helpers -------------------------------------------------------------------------------

function sessionsOn(sessions: readonly WorkoutSessionSummaryResponse[], date: string) {
  return sessions.filter((session) => session.local_date === date);
}

// --- Today's workout ------------------------------------------------------------------------------

/**
 * - scheduled: nothing started yet today.
 * - in-progress: the in-progress session was started from today's programme day.
 * - completed: at least one session with status "completed" has today's local date. History does
 *   not say which programme day it was for, so this is "a session was completed", not "today's
 *   workout was completed".
 */
export type TodayStatus = "scheduled" | "in-progress" | "completed";

export interface TodayView {
  /** False when there is no active programme (so "no workout" is not a rest day). */
  hasProgramme: boolean;
  /** Today's programme day, or null on a rest day or without a programme. */
  day: ScheduleDay | null;
  status: TodayStatus;
  /** Completed sessions with today's local date. Abandoned and in-progress ones are not counted. */
  completedToday: number;
  /** An in-progress session that is NOT today's programme day (manual, another day's, or on a rest day). */
  otherInProgress: { title: string | null; startedOn: string } | null;
}

export function buildTodayView(input: {
  schedule: readonly ScheduleRow[] | null;
  week: CurrentWeek;
  /** The in-progress session from /workout-sessions/current, if any. */
  current: WorkoutSessionResponse | null;
  /** This week's history (any status). */
  sessions: readonly WorkoutSessionSummaryResponse[];
}): TodayView {
  const { schedule, week, current, sessions } = input;
  const day = schedule?.[week.weekday]?.day ?? null;
  const completedToday = sessionsOn(sessions, week.today).filter((s) => s.status === "completed").length;

  const inProgress = current !== null && current.status === "in_progress" ? current : null;
  const matches = inProgress !== null && day !== null && inProgress.programme_day_id === day.id;

  let status: TodayStatus = "scheduled";
  if (matches) status = "in-progress";
  else if (completedToday > 0) status = "completed";

  return {
    hasProgramme: schedule !== null,
    day,
    status,
    completedToday,
    otherInProgress:
      inProgress !== null && !matches ? { title: inProgress.title, startedOn: inProgress.local_date } : null,
  };
}

// --- This week ------------------------------------------------------------------------------------

/**
 * - completed / in-progress / abandoned: from sessions with that local date (completed wins, then
 *   in-progress, then abandoned).
 * - scheduled / rest: today or a later day, from the current programme.
 * - unscheduled: today or later, but there is no active programme.
 * - plan-unknown: today or later, and the programme could not be loaded, so nothing is known.
 * - no-session: a past day with no session. NOT "missed": the past schedule is unknown.
 * - before-tracking: a day before the tracking start date, with no session.
 */
export type WeekDayStatus =
  | "completed"
  | "in-progress"
  | "abandoned"
  | "scheduled"
  | "rest"
  | "unscheduled"
  | "plan-unknown"
  | "no-session"
  | "before-tracking";

export interface WeekDayView {
  date: string;
  weekday: number;
  label: string;
  isToday: boolean;
  /** Completed session title(s) joined, else today/future scheduled workout name; null if none. */
  name: string | null;
  status: WeekDayStatus;
  completedSessions: number;
}

export interface WeekOverview {
  days: WeekDayView[];
  /** Completed sessions this week (two on one day count twice). Abandoned and in-progress are not. */
  completedSessions: number;
  /** Weekdays with a workout in the CURRENT programme (not the historical schedule). */
  scheduledDays: number;
  /** True when the whole week is before the tracking start date. */
  beforeTracking: boolean;
}

export function buildWeekOverview(input: {
  /** The programme's schedule; null = there is no active programme; undefined = unknown (it failed to load). */
  schedule: readonly ScheduleRow[] | null | undefined;
  sessions: readonly WorkoutSessionSummaryResponse[];
  week: CurrentWeek;
  /** The streak endpoint's tracking_since; null or undefined = unknown, so nothing is "before" it. */
  trackingSince: string | null | undefined;
}): WeekOverview {
  const { schedule, sessions, week, trackingSince } = input;
  const inWeek = sessions.filter((s) => s.local_date >= week.dates[0] && s.local_date <= week.dates[6]);

  const days = week.dates.map((date, weekday): WeekDayView => {
    const onDay = sessionsOn(inWeek, date);
    const completed = onDay.filter((s) => s.status === "completed");
    const scheduled = schedule?.[weekday]?.day ?? null;
    const isToday = date === week.today;
    const isPast = date < week.today;
    const titles = completed.map((s) => s.title).filter((t): t is string => !!t);

    let status: WeekDayStatus;
    if (completed.length > 0) status = "completed";
    else if (onDay.some((s) => s.status === "in_progress")) status = "in-progress";
    else if (onDay.some((s) => s.status === "abandoned")) status = "abandoned";
    else if (isPast) status = trackingSince && date < trackingSince ? "before-tracking" : "no-session";
    else if (schedule === undefined) status = "plan-unknown";
    else if (schedule === null) status = "unscheduled";
    else status = scheduled ? "scheduled" : "rest";

    const name = titles.length > 0 ? [...new Set(titles)].join(", ") : isPast ? null : scheduled?.name ?? null;
    return { date, weekday, label: WEEKDAY_SHORT_NAMES[weekday], isToday, name, status, completedSessions: completed.length };
  });

  return {
    days,
    completedSessions: days.reduce((sum, d) => sum + d.completedSessions, 0),
    scheduledDays: schedule?.filter((row) => row.day !== null).length ?? 0,
    beforeTracking: !!trackingSince && week.dates[6] < trackingSince,
  };
}
