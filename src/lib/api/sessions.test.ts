import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { SessionHistoryResponse, WorkoutSessionResponse } from "../../types/workouts.ts";
import { ApiError } from "./client.ts";
import { getCurrentSession, getSession, getSessionHistory } from "./sessions.ts";
import { installApiTestEnv, json, query, stubFetch } from "./test-support.ts";

installApiTestEnv();

const session: WorkoutSessionResponse = {
  id: 7, status: "in_progress", title: "Push", started_at: "2026-12-13T09:30:00Z", completed_at: null, local_date: "2026-12-13",
  duration_seconds: 600, programme_id: 3, programme_day_id: 10,
  exercises: [{ id: 1, position: 0, exercise_id: null, name: "Bench Press", completed: false, target_sets: 3, target_reps: 8, target_weight: "60.00", sets: [{ set_number: 1, reps: 8, weight: null }] }],
};

describe("getCurrentSession", () => {
  it("calls GET /workout-sessions/current", async () => {
    const { url, init } = stubFetch(() => json(session));
    assert.deepEqual(await getCurrentSession(), session);
    assert.equal(url().pathname, "/workout-sessions/current");
    assert.equal(url().search, "");
    assert.equal(init().credentials, "include");
  });

  it("returns null (not undefined) when there is no active session", async () => {
    stubFetch(() => json(null));
    assert.equal(await getCurrentSession(), null);
  });

  it("propagates errors", async () => {
    stubFetch(() => json({ detail: "x" }, 500));
    await assert.rejects(getCurrentSession(), (e: unknown) => e instanceof ApiError && e.status === 500);
  });
});

describe("getSession", () => {
  it("puts the numeric id in the path and keeps nulls and decimal strings as sent", async () => {
    const { url } = stubFetch(() => json(session));
    const result = await getSession(7);
    assert.equal(url().pathname, "/workout-sessions/7");
    assert.equal(result.completed_at, null);
    assert.equal(result.exercises[0].exercise_id, null);
    assert.equal(result.exercises[0].target_weight, "60.00");
    assert.equal(result.exercises[0].sets[0].weight, null);
  });

  it("rejects ids outside 1..2147483647 before sending", async () => {
    const { stub } = stubFetch();
    for (const id of [0, -5, 2.5, Number.NaN, 2_147_483_648]) await assert.rejects(async () => getSession(id), RangeError);
    assert.equal(stub.mock.callCount(), 0);
  });

  it("propagates a 404", async () => {
    stubFetch(() => json({ detail: "Workout session not found" }, 404));
    await assert.rejects(getSession(1), (e: unknown) => e instanceof ApiError && e.status === 404);
  });
});

describe("getSessionHistory", () => {
  const page: SessionHistoryResponse = { items: [], next_before_started_at: "2026-12-10T08:00:00.500000Z", next_before_id: 41 };

  it("sends no query by default", async () => {
    const { url } = stubFetch(() => json(page));
    assert.deepEqual(await getSessionHistory(), page);
    assert.equal(url().pathname, "/workout-sessions");
    assert.equal(url().search, "");
  });

  it("sends limit, and the cursor as before_started_at and before_id", async () => {
    const { url } = stubFetch(() => json(page));
    await getSessionHistory({ limit: 10, before: { startedAt: "2026-12-10T08:00:00.500000Z", id: 41 } });
    assert.deepEqual(query(url()), { limit: "10", before_started_at: "2026-12-10T08:00:00.500000Z", before_id: "41" });
  });

  it("encodes a +hh:mm offset so the plus sign survives", async () => {
    const { url } = stubFetch(() => json(page));
    await getSessionHistory({ before: { startedAt: "2026-12-10T08:00:00+00:00", id: 2 } });
    assert.match(String(url()), /before_started_at=2026-12-10T08%3A00%3A00%2B00%3A00/);
    assert.equal(url().searchParams.get("before_started_at"), "2026-12-10T08:00:00+00:00");
  });

  it("omits undefined parameters", async () => {
    const { url } = stubFetch(() => json(page));
    await getSessionHistory({ limit: undefined, before: undefined });
    assert.equal(url().search, "");
  });

  it("accepts the limit bounds and rejects others before sending", async () => {
    const { stub, url } = stubFetch(() => json(page));
    await getSessionHistory({ limit: 1 });
    await getSessionHistory({ limit: 100 });
    assert.equal(url(0).searchParams.get("limit"), "1");
    assert.equal(url(1).searchParams.get("limit"), "100");
    for (const limit of [0, 101, -1, 2.5, Number.NaN]) await assert.rejects(async () => getSessionHistory({ limit }), RangeError, String(limit));
    assert.equal(stub.mock.callCount(), 2);
  });

  it("rejects a bad cursor: naive datetime, garbage, or an invalid id", async () => {
    const { stub } = stubFetch(() => json(page));
    for (const startedAt of ["2026-12-10T08:00:00", "2026-12-10", "yesterday", ""]) {
      await assert.rejects(async () => getSessionHistory({ before: { startedAt, id: 1 } }), RangeError, startedAt);
    }
    for (const id of [0, -1, 1.5, 2_147_483_648]) {
      await assert.rejects(async () => getSessionHistory({ before: { startedAt: "2026-12-10T08:00:00Z", id } }), RangeError, String(id));
    }
    assert.equal(stub.mock.callCount(), 0);
  });

  it("returns the last page's null cursor unchanged", async () => {
    stubFetch(() => json({ items: [], next_before_started_at: null, next_before_id: null }));
    const result = await getSessionHistory();
    assert.equal(result.next_before_started_at, null);
    assert.equal(result.next_before_id, null);
  });

  it("propagates a 422", async () => {
    stubFetch(() => json({ detail: [{ loc: ["query", "limit"], msg: "bad", type: "value_error" }] }, 422));
    await assert.rejects(getSessionHistory(), (e: unknown) => e instanceof ApiError && e.fieldErrors[0]?.field === "limit");
  });
});
