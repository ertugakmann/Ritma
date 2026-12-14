import type { SessionHistoryCursor, SessionHistoryResponse, WorkoutSessionSummaryResponse } from "../../types/workouts.ts";
import { getSessionHistory } from "../api/sessions.ts";
import { addDays, localDateIn } from "../dates.ts";
import { durationParts, formatCalendarDate, formatCalendarDateWithYear } from "../format.ts";

/** Recent Activity shows completed workouts only, five at a time (well under the backend's maximum of 100). */
export const ACTIVITY_PAGE_SIZE = 5;

/** One page of completed sessions, newest first. The status filter is sent on every page, first or later. */
export function loadCompletedPage(before: SessionHistoryCursor | null, signal?: AbortSignal): Promise<SessionHistoryResponse> {
  return getSessionHistory(
    { limit: ACTIVITY_PAGE_SIZE, status: "completed", ...(before ? { before } : {}) },
    { signal },
  );
}

/** What the list holds: the sessions shown so far and where the next page starts (null = no more). */
export interface ActivityState {
  items: WorkoutSessionSummaryResponse[];
  cursor: SessionHistoryCursor | null;
}

export function activityFromFirstPage(page: SessionHistoryResponse): ActivityState {
  return { items: completedOnly(page.items), cursor: nextCursor(page) };
}

/** The state after a further page arrives: new sessions appended without repeats, the cursor moved on. */
export function activityAfterPage(state: ActivityState, page: SessionHistoryResponse): ActivityState {
  return { items: mergeSessions(state.items, page.items), cursor: nextCursor(page) };
}

/**
 * True only when there is truly nothing to show: no sessions AND no further page. An empty list
 * with a cursor (an older or inconsistent backend that did not apply the filter) is not "no
 * workouts yet", because older pages may still hold completed ones.
 */
export function isHistoryEmpty(state: ActivityState): boolean {
  return state.items.length === 0 && state.cursor === null;
}

/** What a screen reader hears after a page arrives (the list itself is not re-read). */
export function describeLoaded(added: number, hasMore: boolean): string {
  if (added === 0) return hasMore ? "No new workouts on that page." : "No more workouts to show.";
  return `Loaded ${added} more ${added === 1 ? "workout" : "workouts"}.`;
}

/**
 * The next page's cursor, exactly as the previous response gave it, or null on the last page.
 * The backend sends both fields together or neither; a response with only one is treated as the
 * end rather than guessing the missing half.
 */
export function nextCursor(page: Pick<SessionHistoryResponse, "next_before_started_at" | "next_before_id">): SessionHistoryCursor | null {
  if (page.next_before_started_at === null || page.next_before_id === null) return null;
  return { startedAt: page.next_before_started_at, id: page.next_before_id };
}

/**
 * Completed sessions only. The request already asks the backend for completed ones; this is the
 * second line of defence so an abandoned or in-progress session can never be shown as activity.
 */
export function completedOnly(items: readonly WorkoutSessionSummaryResponse[]): WorkoutSessionSummaryResponse[] {
  return items.filter((item) => item.status === "completed");
}

/** `incoming` appended after `existing`, keeping the order and skipping any id already shown. */
export function mergeSessions(
  existing: readonly WorkoutSessionSummaryResponse[],
  incoming: readonly WorkoutSessionSummaryResponse[],
): WorkoutSessionSummaryResponse[] {
  const seen = new Set(existing.map((s) => s.id));
  const added = completedOnly(incoming).filter((s) => !seen.has(s.id) && seen.add(s.id));
  return [...existing, ...added];
}

export const UNTITLED_WORKOUT = "Unscheduled workout";

export interface ActivityItem {
  id: number;
  title: string;
  /** The user's calendar date at the start, YYYY-MM-DD (the server worked it out in their timezone). */
  isoDate: string;
  /** "Today", "Yesterday", "Mon 7 Dec", or with the year when it is not this year. */
  dateLabel: string;
  /** "45 min", "1.5 h", or null when the duration is unusable. */
  duration: string | null;
  /** "4 exercises · 3 done · 12 sets", with parts left out when they are not usable numbers. */
  summary: string;
}

const isCount = (n: unknown): n is number => typeof n === "number" && Number.isInteger(n) && n >= 0;
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * A session as the list shows it. `local_date` is already the user's calendar date (decided by
 * the backend in their timezone), so it is never reinterpreted; only "today" and "yesterday" and
 * the year depend on the clock, and those use the user's IANA timezone, not the browser's.
 * An unknown timezone just gives plain dates. A missing title is a manual workout.
 */
export function describeActivity(session: WorkoutSessionSummaryResponse, timeZone: string | null, now: Date): ActivityItem {
  let today: string | null = null;
  if (timeZone) {
    try {
      today = localDateIn(timeZone, now);
    } catch {
      today = null; // unknown timezone: no relative labels
    }
  }
  let dateLabel: string;
  try {
    if (today !== null && session.local_date === today) dateLabel = "Today";
    else if (today !== null && session.local_date === addDays(today, -1)) dateLabel = "Yesterday";
    else if (today !== null && session.local_date.slice(0, 4) !== today.slice(0, 4)) dateLabel = formatCalendarDateWithYear(session.local_date);
    else dateLabel = formatCalendarDate(session.local_date);
  } catch {
    dateLabel = String(session.local_date ?? "");
  }

  let duration: string | null = null;
  if (typeof session.duration_seconds === "number" && Number.isFinite(session.duration_seconds) && session.duration_seconds >= 0) {
    const { value, unit } = durationParts(session.duration_seconds);
    duration = unit ? `${value} ${unit}` : value;
  }

  const parts: string[] = [];
  if (isCount(session.exercise_count)) {
    parts.push(plural(session.exercise_count, "exercise", "exercises"));
    if (session.exercise_count > 0 && isCount(session.completed_exercise_count)) {
      parts.push(`${session.completed_exercise_count} done`);
    }
  }
  if (isCount(session.set_count)) parts.push(plural(session.set_count, "set", "sets"));

  return {
    id: session.id,
    title: session.title?.trim() || UNTITLED_WORKOUT,
    isoDate: session.local_date,
    dateLabel,
    duration,
    summary: parts.join(" · "),
  };
}
