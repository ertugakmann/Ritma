import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { WorkoutSessionResponse, WorkoutSessionSummaryResponse } from "../../types/workouts.ts";
import type { ScheduleRow } from "../programmes/schedule.ts";
import { currentWeek } from "../week.ts";
import { buildTodayView, buildWeekOverview, collectSessionsSince } from "./overview.ts";
import type { HistoryPage } from "./overview.ts";

let nextId = 1;
function session(local_date: string, status: WorkoutSessionSummaryResponse["status"] = "completed", title: string | null = "Push"): WorkoutSessionSummaryResponse {
  const id = nextId++;
  return {
    id, status, title, local_date, started_at: `${local_date}T08:00:00Z`, completed_at: null,
    duration_seconds: 0, exercise_count: 0, completed_exercise_count: 0, set_count: 0,
  };
}

function current(overrides: Partial<WorkoutSessionResponse> = {}): WorkoutSessionResponse {
  return {
    id: 99, status: "in_progress", title: "Push", started_at: "2026-12-09T08:00:00Z", completed_at: null,
    local_date: "2026-12-09", duration_seconds: 0, programme_id: 1, programme_day_id: 10, exercises: [], ...overrides,
  };
}

/** Programme with Push (id 10) on Wednesday and Pull (id 11) on Friday. */
const schedule: ScheduleRow[] = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map(
  (weekdayName, weekday) => ({
    weekday,
    weekdayName,
    day: weekday === 2 ? { id: 10, name: "Push", exercises: [] } : weekday === 4 ? { id: 11, name: "Pull", exercises: [] } : null,
  }),
);

// Wednesday 9 December 2026 at noon UTC.
const week = currentWeek("UTC", new Date("2026-12-09T12:00:00Z"));

describe("today's weekday uses the user's timezone", () => {
  it("picks a different programme day than the browser-free UTC date would", () => {
    // 23:30 UTC on Wednesday is already Thursday 09:30 in Sydney.
    const now = new Date("2026-12-09T23:30:00Z");
    const sydney = buildTodayView({ schedule, week: currentWeek("Australia/Sydney", now), current: null, sessions: [] });
    const utc = buildTodayView({ schedule, week: currentWeek("UTC", now), current: null, sessions: [] });
    assert.equal(sydney.day, null); // Thursday is a rest day
    assert.equal(utc.day?.name, "Push"); // still Wednesday
  });
});

describe("buildTodayView", () => {
  it("is scheduled with the day's exercises when nothing has happened", () => {
    const view = buildTodayView({ schedule, week, current: null, sessions: [] });
    assert.deepEqual([view.hasProgramme, view.day?.name, view.status, view.completedToday, view.otherInProgress], [true, "Push", "scheduled", 0, null]);
  });

  it("is a rest day with a programme but no workout today", () => {
    const view = buildTodayView({ schedule, week: currentWeek("UTC", new Date("2026-12-10T12:00:00Z")), current: null, sessions: [] });
    assert.equal(view.hasProgramme, true);
    assert.equal(view.day, null);
  });

  it("reports no programme distinctly from a rest day", () => {
    const view = buildTodayView({ schedule: null, week, current: null, sessions: [] });
    assert.deepEqual([view.hasProgramme, view.day], [false, null]);
  });

  it("is in progress only when the current session came from today's programme day", () => {
    const same = buildTodayView({ schedule, week, current: current({ programme_day_id: 10 }), sessions: [] });
    assert.equal(same.status, "in-progress");
    const other = buildTodayView({ schedule, week, current: current({ programme_day_id: 11, title: "Pull" }), sessions: [] });
    assert.equal(other.status, "scheduled");
    assert.deepEqual(other.otherInProgress, { title: "Pull", startedOn: "2026-12-09" });
    const manual = buildTodayView({ schedule, week, current: current({ programme_day_id: null, title: null }), sessions: [] });
    assert.equal(manual.otherInProgress?.title, null);
  });

  it("flags an in-progress session on a rest day or without a programme as 'other'", () => {
    const rest = buildTodayView({ schedule, week: currentWeek("UTC", new Date("2026-12-10T12:00:00Z")), current: current(), sessions: [] });
    assert.ok(rest.otherInProgress);
    const none = buildTodayView({ schedule: null, week, current: current(), sessions: [] });
    assert.ok(none.otherInProgress);
  });

  it("counts a completed session today, but not abandoned, in-progress or other-day ones", () => {
    const sessions = [session("2026-12-09", "abandoned"), session("2026-12-09", "in_progress"), session("2026-12-08", "completed")];
    const none = buildTodayView({ schedule, week, current: null, sessions });
    assert.deepEqual([none.completedToday, none.status], [0, "scheduled"]);
    const done = buildTodayView({ schedule, week, current: null, sessions: [...sessions, session("2026-12-09"), session("2026-12-09")] });
    assert.deepEqual([done.completedToday, done.status], [2, "completed"]);
  });

  it("prefers in-progress over completed", () => {
    const view = buildTodayView({ schedule, week, current: current(), sessions: [session("2026-12-09")] });
    assert.equal(view.status, "in-progress");
  });
});

describe("buildWeekOverview", () => {
  const statuses = (o: ReturnType<typeof buildWeekOverview>) => o.days.map((d) => d.status);

  it("runs Monday to Sunday and marks today", () => {
    const o = buildWeekOverview({ schedule, sessions: [], week, trackingSince: "2026-01-01" });
    assert.deepEqual(o.days.map((d) => d.date), ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13"]);
    assert.deepEqual(o.days.map((d) => d.label), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
    assert.deepEqual(o.days.map((d) => d.isToday), [false, false, true, false, false, false, false]);
  });

  it("never calls a past day missed: it is 'no-session'", () => {
    const o = buildWeekOverview({ schedule, sessions: [], week, trackingSince: "2026-01-01" });
    assert.deepEqual(statuses(o), ["no-session", "no-session", "scheduled", "rest", "scheduled", "rest", "rest"]);
    assert.equal(o.days[0].name, null); // the past schedule is unknown, so no name is invented
    assert.equal(o.days[2].name, "Push");
  });

  it("counts completed sessions and ignores abandoned and in-progress ones", () => {
    const sessions = [
      session("2026-12-07", "completed", "Push"),
      session("2026-12-08", "abandoned"),
      session("2026-12-09", "in_progress"),
      session("2026-12-07", "completed", "Push"),
    ];
    const o = buildWeekOverview({ schedule, sessions, week, trackingSince: "2026-01-01" });
    assert.equal(o.completedSessions, 2);
    assert.deepEqual(statuses(o).slice(0, 3), ["completed", "abandoned", "in-progress"]);
    assert.equal(o.days[0].completedSessions, 2);
    assert.equal(o.days[0].name, "Push");
  });

  it("lets a completed session win over an abandoned one on the same day", () => {
    const o = buildWeekOverview({ schedule, sessions: [session("2026-12-08", "abandoned"), session("2026-12-08", "completed", "Legs")], week, trackingSince: null });
    assert.equal(o.days[1].status, "completed");
    assert.equal(o.days[1].name, "Legs");
  });

  it("shows a completed session on a day the current programme calls rest", () => {
    const o = buildWeekOverview({ schedule, sessions: [session("2026-12-10", "completed", "Extra")], week, trackingSince: null });
    assert.equal(o.days[3].status, "completed");
  });

  it("ignores sessions outside the week (before Monday, after Sunday)", () => {
    const sessions = [session("2026-12-06"), session("2026-12-14"), session("2026-12-13")];
    const o = buildWeekOverview({ schedule, sessions, week, trackingSince: null });
    assert.equal(o.completedSessions, 1);
    assert.equal(o.days[6].status, "completed");
  });

  it("treats days before the tracking start date honestly", () => {
    const o = buildWeekOverview({ schedule, sessions: [], week, trackingSince: "2026-12-09" });
    assert.deepEqual(statuses(o).slice(0, 3), ["before-tracking", "before-tracking", "scheduled"]);
    assert.equal(o.beforeTracking, false);
  });

  it("keeps a real session even before the tracking start date", () => {
    const o = buildWeekOverview({ schedule, sessions: [session("2026-12-07")], week, trackingSince: "2026-12-09" });
    assert.equal(o.days[0].status, "completed");
  });

  it("flags a week that is entirely before tracking, and not one that ends on the start date", () => {
    assert.equal(buildWeekOverview({ schedule, sessions: [], week, trackingSince: "2026-12-14" }).beforeTracking, true);
    assert.equal(buildWeekOverview({ schedule, sessions: [], week, trackingSince: "2026-12-13" }).beforeTracking, false);
  });

  it("does not guess tracking when it is unknown", () => {
    for (const trackingSince of [null, undefined]) {
      const o = buildWeekOverview({ schedule, sessions: [], week, trackingSince });
      assert.equal(o.days[0].status, "no-session");
      assert.equal(o.beforeTracking, false);
    }
  });

  it("has no scheduled days without a programme, and today onward is 'unscheduled'", () => {
    const o = buildWeekOverview({ schedule: null, sessions: [], week, trackingSince: null });
    assert.equal(o.scheduledDays, 0);
    assert.deepEqual(statuses(o).slice(2), Array(5).fill("unscheduled"));
  });

  it("is 'plan-unknown', never 'unscheduled', when the programme failed to load", () => {
    const failed = buildWeekOverview({ schedule: undefined, sessions: [], week, trackingSince: "2026-01-01" });
    assert.deepEqual(statuses(failed).slice(2), Array(5).fill("plan-unknown"));
    assert.ok(!statuses(failed).includes("unscheduled"));
    assert.equal(failed.scheduledDays, 0);
    assert.equal(failed.days[0].status, "no-session"); // past days do not depend on the plan
    const none = buildWeekOverview({ schedule: null, sessions: [], week, trackingSince: "2026-01-01" });
    assert.ok(!statuses(none).includes("plan-unknown"));
  });

  it("still shows today's session when the plan is unknown", () => {
    const o = buildWeekOverview({ schedule: undefined, sessions: [session("2026-12-09")], week, trackingSince: null });
    assert.equal(o.days[2].status, "completed");
  });

  it("counts scheduled days from the current programme", () => {
    assert.equal(buildWeekOverview({ schedule, sessions: [], week, trackingSince: null }).scheduledDays, 2);
  });

  it("turns the week over at the user's midnight (Sunday night UTC is Monday in Sydney)", () => {
    const now = new Date("2026-12-13T23:30:00Z"); // Sunday UTC, Monday 14 December in Sydney
    const sydney = currentWeek("Australia/Sydney", now);
    const o = buildWeekOverview({ schedule, sessions: [session("2026-12-13")], week: sydney, trackingSince: null });
    assert.equal(o.days[0].date, "2026-12-14");
    assert.equal(o.days[0].isToday, true);
    assert.equal(o.completedSessions, 0); // last Sunday's session belongs to the previous week
  });
});

describe("collectSessionsSince", () => {
  const page = (items: WorkoutSessionSummaryResponse[], more = false): HistoryPage => ({
    items,
    next_before_started_at: more ? "2026-12-01T00:00:00Z" : null,
    next_before_id: more ? 7 : null,
  });

  it("returns one page when history ends", async () => {
    const items = [session("2026-12-09"), session("2026-12-08")];
    assert.deepEqual(await collectSessionsSince(async () => page(items), "2026-12-07"), items);
  });

  it("stops after the page that reaches before the week, dropping older rows", async () => {
    const pages = [page([session("2026-12-09"), session("2026-12-07")], true), page([session("2026-12-06"), session("2026-12-05")], true), page([session("2026-12-01")])];
    const calls: unknown[] = [];
    const out = await collectSessionsSince(async (before) => {
      calls.push(before);
      return pages[calls.length - 1];
    }, "2026-12-07");
    assert.deepEqual(out.map((s) => s.local_date), ["2026-12-09", "2026-12-07"]);
    assert.equal(calls.length, 2);
    assert.equal(calls[0], undefined);
    assert.deepEqual(calls[1], { startedAt: "2026-12-01T00:00:00Z", id: 7 });
  });

  it("keeps reading while a full page is still inside the week", async () => {
    const pages = [page([session("2026-12-09")], true), page([session("2026-12-08")])];
    let n = 0;
    const out = await collectSessionsSince(async () => pages[n++], "2026-12-07");
    assert.equal(out.length, 2);
  });

  it("returns nothing for an empty history", async () => {
    assert.deepEqual(await collectSessionsSince(async () => page([]), "2026-12-07"), []);
  });

  it("throws instead of returning a partial week when the page bound is hit", async () => {
    await assert.rejects(collectSessionsSince(async () => page([session("2026-12-09")], true), "2026-12-07"), RangeError);
  });

  it("propagates request errors", async () => {
    await assert.rejects(collectSessionsSince(async () => { throw new Error("boom"); }, "2026-12-07"), /boom/);
  });
});
