import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { SessionHistoryResponse, WorkoutSessionSummaryResponse } from "../../types/workouts.ts";
import { installApiTestEnv, json, query, stubFetch } from "../api/test-support.ts";
import {
  ACTIVITY_PAGE_SIZE, UNTITLED_WORKOUT, activityAfterPage, activityFromFirstPage, completedOnly, describeActivity, describeLoaded, isHistoryEmpty,
  loadCompletedPage, mergeSessions, nextCursor,
} from "./recent-activity.ts";

installApiTestEnv();

function row(id: number, extra: Partial<WorkoutSessionSummaryResponse> = {}): WorkoutSessionSummaryResponse {
  return {
    id, status: "completed", title: "Push", local_date: "2026-12-07", started_at: "2026-12-07T09:00:00Z", completed_at: "2026-12-07T09:45:00Z",
    duration_seconds: 2700, exercise_count: 4, completed_exercise_count: 3, set_count: 12, ...extra,
  };
}
const page = (items: WorkoutSessionSummaryResponse[], more: { at: string; id: number } | null = null): SessionHistoryResponse => ({
  items, next_before_started_at: more?.at ?? null, next_before_id: more?.id ?? null,
});

describe("loadCompletedPage", () => {
  it("asks for five completed sessions on the first page, with no cursor", async () => {
    assert.equal(ACTIVITY_PAGE_SIZE, 5);
    const { url } = stubFetch(() => json(page([])));
    await loadCompletedPage(null);
    assert.equal(url().pathname, "/workout-sessions");
    assert.deepEqual(query(url()), { limit: "5", status: "completed" });
  });

  it("keeps the completed filter and sends the cursor exactly as given on later pages", async () => {
    const { url } = stubFetch(() => json(page([])));
    await loadCompletedPage({ startedAt: "2026-12-01T08:00:00.123456Z", id: 41 });
    assert.deepEqual(query(url()), { limit: "5", status: "completed", before_started_at: "2026-12-01T08:00:00.123456Z", before_id: "41" });
  });
});

describe("cursor and first page", () => {
  it("takes the cursor from the response, and is null on the last page", () => {
    assert.deepEqual(nextCursor(page([], { at: "2026-12-01T08:00:00Z", id: 4 })), { startedAt: "2026-12-01T08:00:00Z", id: 4 });
    assert.equal(nextCursor(page([])), null);
  });

  it("treats a half cursor as the end instead of inventing the other half", () => {
    assert.equal(nextCursor({ next_before_started_at: "2026-12-01T08:00:00Z", next_before_id: null }), null);
    assert.equal(nextCursor({ next_before_started_at: null, next_before_id: 4 }), null);
  });

  it("an empty history is empty with no cursor", () => {
    assert.deepEqual(activityFromFirstPage(page([])), { items: [], cursor: null });
  });

  it("keeps five sessions and the cursor for 'Load more'", () => {
    const state = activityFromFirstPage(page([9, 8, 7, 6, 5].map((id) => row(id)), { at: "2026-12-02T00:00:00Z", id: 5 }));
    assert.deepEqual(state.items.map((s) => s.id), [9, 8, 7, 6, 5]);
    assert.deepEqual(state.cursor, { startedAt: "2026-12-02T00:00:00Z", id: 5 });
  });
});

describe("abandoned and in-progress sessions are never activity", () => {
  const mixed = [row(1), row(2, { status: "abandoned" }), row(3, { status: "in_progress" }), row(4)];

  it("completedOnly drops them even if the server sent them", () => {
    assert.deepEqual(completedOnly(mixed).map((s) => s.id), [1, 4]);
  });

  it("first pages and later pages both drop them", () => {
    assert.deepEqual(activityFromFirstPage(page(mixed)).items.map((s) => s.id), [1, 4]);
    assert.deepEqual(activityAfterPage({ items: [row(9)], cursor: null }, page(mixed)).items.map((s) => s.id), [9, 1, 4]);
  });
});

describe("loading more", () => {
  it("appends each page in order, moves the cursor, and ends when the cursor is null", () => {
    let state = activityFromFirstPage(page([12, 11, 10, 9, 8].map((id) => row(id)), { at: "t8", id: 8 }));
    state = activityAfterPage(state, page([7, 6, 5, 4, 3].map((id) => row(id)), { at: "t3", id: 3 }));
    assert.deepEqual(state.cursor, { startedAt: "t3", id: 3 });
    state = activityAfterPage(state, page([2, 1].map((id) => row(id))));
    assert.deepEqual(state.items.map((s) => s.id), [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]);
    assert.equal(state.cursor, null);
  });

  it("never repeats a session, whether it repeats an earlier page or itself", () => {
    const merged = mergeSessions([row(5), row(4)], [row(4), row(3), row(3), row(5), row(2)]);
    assert.deepEqual(merged.map((s) => s.id), [5, 4, 3, 2]);
  });

  it("an empty page changes nothing but the cursor", () => {
    const before = { items: [row(1)], cursor: { startedAt: "t", id: 1 } };
    assert.deepEqual(activityAfterPage(before, page([])), { items: before.items, cursor: null });
  });

  it("does not change its inputs", () => {
    const existing = [row(2)];
    const copy = JSON.parse(JSON.stringify(existing));
    mergeSessions(existing, [row(1)]);
    assert.deepEqual(existing, copy);
  });
});

describe("describeActivity", () => {
  // 23:30 UTC on Mon 14 Dec is already Tue 15 Dec in Auckland.
  const now = new Date("2026-12-14T23:30:00Z");

  it("says Today / Yesterday in the USER's timezone, not the machine's or UTC", () => {
    assert.equal(describeActivity(row(1, { local_date: "2026-12-15" }), "Pacific/Auckland", now).dateLabel, "Today");
    assert.equal(describeActivity(row(1, { local_date: "2026-12-14" }), "Pacific/Auckland", now).dateLabel, "Yesterday");
    assert.equal(describeActivity(row(1, { local_date: "2026-12-14" }), "UTC", now).dateLabel, "Today");
    assert.equal(describeActivity(row(1, { local_date: "2026-12-13" }), "UTC", now).dateLabel, "Yesterday");
  });

  it("uses the stored local date as it is, with the weekday, and adds the year when it is not this year", () => {
    assert.equal(describeActivity(row(1, { local_date: "2026-12-07" }), "UTC", now).dateLabel, "Mon 7 Dec");
    assert.match(describeActivity(row(1, { local_date: "2025-12-29" }), "UTC", now).dateLabel, /2025/);
    assert.equal(describeActivity(row(1, { local_date: "2026-12-07" }), "UTC", now).isoDate, "2026-12-07");
  });

  it("handles a year boundary for Yesterday", () => {
    const newYear = new Date("2027-01-01T05:00:00Z");
    assert.equal(describeActivity(row(1, { local_date: "2026-12-31" }), "UTC", newYear).dateLabel, "Yesterday");
  });

  it("falls back to plain dates for an unknown or missing timezone", () => {
    for (const tz of ["Mars/Olympus", null]) {
      assert.equal(describeActivity(row(1, { local_date: "2026-12-14" }), tz, now).dateLabel, "Mon 14 Dec");
    }
  });

  it("formats durations like the rest of the dashboard: minutes, then hours with one decimal", () => {
    const d = (seconds: number) => describeActivity(row(1, { duration_seconds: seconds }), "UTC", now).duration;
    assert.deepEqual([d(0), d(45 * 60), d(59.5 * 60), d(5400), d(7200)], ["0 min", "45 min", "1 h", "1.5 h", "2 h"]);
  });

  it("describes counts, leaving out 'done' for an empty workout", () => {
    assert.equal(describeActivity(row(1), "UTC", now).summary, "4 exercises · 3 done · 12 sets");
    assert.equal(describeActivity(row(1, { exercise_count: 1, completed_exercise_count: 0, set_count: 1 }), "UTC", now).summary, "1 exercise · 0 done · 1 set");
    assert.equal(describeActivity(row(1, { exercise_count: 0, completed_exercise_count: 0, set_count: 0 }), "UTC", now).summary, "0 exercises · 0 sets");
  });

  it("calls a session without a title an unscheduled workout, also for a blank one", () => {
    assert.equal(describeActivity(row(1, { title: null }), "UTC", now).title, UNTITLED_WORKOUT);
    assert.equal(describeActivity(row(1, { title: "   " }), "UTC", now).title, UNTITLED_WORKOUT);
    assert.equal(describeActivity(row(1, { title: "Leg day" }), "UTC", now).title, "Leg day");
  });

  it("never throws or invents values for missing or malformed fields", () => {
    const broken = { id: 7, status: "completed", title: null, local_date: "not-a-date", started_at: "x", completed_at: null } as unknown as WorkoutSessionSummaryResponse;
    const item = describeActivity(broken, "UTC", now);
    assert.deepEqual([item.duration, item.summary, item.title], [null, "", UNTITLED_WORKOUT]);
    const odd = describeActivity(row(1, { duration_seconds: Number.NaN, exercise_count: -1, set_count: 2.5 }), "UTC", now);
    assert.deepEqual([odd.duration, odd.summary], [null, ""]);
  });
});

describe("isHistoryEmpty (an empty list is only 'no workouts yet' when there is no further page)", () => {
  it("is empty with no items and no cursor", () => {
    assert.equal(isHistoryEmpty({ items: [], cursor: null }), true);
    assert.equal(isHistoryEmpty(activityFromFirstPage(page([]))), true);
  });

  it("is NOT empty when the list is empty but a cursor remains (an older backend ignoring the filter)", () => {
    const onlyAbandoned = activityFromFirstPage(page([row(1, { status: "abandoned" }), row(2, { status: "in_progress" })], { at: "2026-12-01T00:00:00Z", id: 2 }));
    assert.deepEqual(onlyAbandoned.items, []); // still filtered to completed
    assert.deepEqual(onlyAbandoned.cursor, { startedAt: "2026-12-01T00:00:00Z", id: 2 });
    assert.equal(isHistoryEmpty(onlyAbandoned), false);
  });

  it("is not empty with items, with or without a cursor", () => {
    assert.equal(isHistoryEmpty({ items: [row(1)], cursor: null }), false);
    assert.equal(isHistoryEmpty({ items: [row(1)], cursor: { startedAt: "t", id: 1 } }), false);
  });

  it("a later page that finds completed sessions fills the list and finishes the paging", () => {
    const first = activityFromFirstPage(page([row(1, { status: "abandoned" })], { at: "2026-12-01T00:00:00Z", id: 1 }));
    const next = activityAfterPage(first, page([row(7)]));
    assert.deepEqual(next.items.map((s) => s.id), [7]);
    assert.equal(next.cursor, null);
    assert.equal(isHistoryEmpty(next), false);
  });
});

describe("describeLoaded", () => {
  it("announces how many workouts arrived, singular and plural", () => {
    assert.equal(describeLoaded(1, true), "Loaded 1 more workout.");
    assert.equal(describeLoaded(5, false), "Loaded 5 more workouts.");
  });

  it("announces an empty page, by whether more pages remain", () => {
    assert.equal(describeLoaded(0, false), "No more workouts to show.");
    assert.equal(describeLoaded(0, true), "No new workouts on that page.");
  });
});
