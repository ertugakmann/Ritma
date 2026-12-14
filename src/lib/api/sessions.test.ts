import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { SessionHistoryResponse, WorkoutSessionResponse } from "../../types/workouts.ts";
import { ApiError } from "./client.ts";
import {
  abandonSession, addSessionExercise, endSession, getCurrentSession, getSession, getSessionHistory,
  removeSessionExercise, replaceExerciseSets, setSessionExerciseCompleted, startSession,
} from "./sessions.ts";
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

describe("session mutations", () => {
  const entry = { id: 5, position: 0, exercise_id: 2, name: "Row", completed: false, target_sets: null, target_reps: null, target_weight: null, sets: [] };

  it("startSession sends {} for a manual session and the day id otherwise", async () => {
    const manual = stubFetch(() => json(session, 201));
    assert.deepEqual(await startSession(), session);
    assert.equal(manual.init().method, "POST");
    assert.equal(manual.url().pathname, "/workout-sessions");
    assert.equal(manual.init().body, "{}");
    const planned = stubFetch(() => json(session, 201));
    await startSession(10);
    assert.equal(planned.init().body, JSON.stringify({ programme_day_id: 10 }));
  });

  it("startSession rejects a bad day id before any request", () => {
    const { stub } = stubFetch();
    assert.throws(() => startSession(0), RangeError);
    assert.throws(() => startSession(1.5), RangeError);
    assert.equal(stub.mock.callCount(), 0);
  });

  it("startSession surfaces the 409 for an already-active session", async () => {
    stubFetch(() => json({ detail: "A workout session is already active." }, 409));
    await assert.rejects(startSession(10), (e: unknown) => e instanceof ApiError && e.status === 409);
  });

  it("addSessionExercise posts exercise_id to the session", async () => {
    const { url, init } = stubFetch(() => json(entry, 201));
    assert.deepEqual(await addSessionExercise(7, 2), entry);
    assert.equal(url().pathname, "/workout-sessions/7/exercises");
    assert.equal(init().method, "POST");
    assert.equal(init().body, JSON.stringify({ exercise_id: 2 }));
  });

  it("setSessionExerciseCompleted patches only `completed`", async () => {
    const { url, init } = stubFetch(() => json({ ...entry, completed: true }));
    assert.equal((await setSessionExerciseCompleted(7, 5, true)).completed, true);
    assert.equal(url().pathname, "/workout-sessions/7/exercises/5");
    assert.equal(init().method, "PATCH");
    assert.equal(init().body, JSON.stringify({ completed: true }));
    assert.throws(() => setSessionExerciseCompleted(7, 5, "yes" as unknown as boolean), TypeError);
  });

  it("replaceExerciseSets puts the whole list, keeping weight strings exactly and null as null", async () => {
    const { url, init } = stubFetch(() => json(entry));
    await replaceExerciseSets(7, 5, [{ reps: 8, weight: "62.50" }, { reps: 0, weight: null }, { reps: 12, weight: "0.1" }]);
    assert.equal(url().pathname, "/workout-sessions/7/exercises/5/sets");
    assert.equal(init().method, "PUT");
    assert.equal(init().body, '{"sets":[{"reps":8,"weight":"62.50"},{"reps":0,"weight":null},{"reps":12,"weight":"0.1"}]}');
  });

  it("replaceExerciseSets sends an empty list to remove every set, and refuses more than 20", async () => {
    const { init, stub } = stubFetch(() => json(entry));
    await replaceExerciseSets(7, 5, []);
    assert.equal(init().body, '{"sets":[]}');
    const tooMany = Array.from({ length: 21 }, () => ({ reps: 5, weight: null }));
    assert.throws(() => replaceExerciseSets(7, 5, tooMany), RangeError);
    assert.equal(stub.mock.callCount(), 1);
  });

  it("removeSessionExercise sends DELETE and accepts the empty 204", async () => {
    const { url, init } = stubFetch(() => new Response(null, { status: 204 }));
    assert.equal(await removeSessionExercise(7, 5), undefined);
    assert.equal(url().pathname, "/workout-sessions/7/exercises/5");
    assert.equal(init().method, "DELETE");
  });

  it("endSession and abandonSession post to their own paths without a body", async () => {
    const ended = stubFetch(() => json({ ...session, status: "completed" }));
    assert.equal((await endSession(7)).status, "completed");
    assert.equal(ended.url().pathname, "/workout-sessions/7/end");
    assert.equal(ended.init().method, "POST");
    assert.equal(ended.init().body, undefined);
    const abandoned = stubFetch(() => json({ ...session, status: "abandoned" }));
    assert.equal((await abandonSession(7)).status, "abandoned");
    assert.equal(abandoned.url().pathname, "/workout-sessions/7/abandon");
    assert.equal(abandoned.init().method, "POST");
  });

  it("rejects bad ids before any request and propagates 404/409/422", async () => {
    const { stub } = stubFetch();
    assert.throws(() => endSession(0), RangeError);
    assert.throws(() => abandonSession(-1), RangeError);
    assert.throws(() => addSessionExercise(7, 0), RangeError);
    assert.throws(() => removeSessionExercise(7, 2_147_483_648), RangeError);
    assert.equal(stub.mock.callCount(), 0);
    for (const status of [404, 409, 422]) {
      stubFetch(() => json({ detail: "x" }, status));
      await assert.rejects(endSession(7), (e: unknown) => e instanceof ApiError && e.status === status);
    }
  });
});

describe("getSessionHistory status filter", () => {
  const page: SessionHistoryResponse = { items: [], next_before_started_at: null, next_before_id: null };

  it("sends status only when given, together with limit and the cursor", async () => {
    const plain = stubFetch(() => json(page));
    await getSessionHistory({ limit: 5 });
    assert.deepEqual(query(plain.url()), { limit: "5" });
    const filtered = stubFetch(() => json(page));
    await getSessionHistory({ limit: 5, status: "completed", before: { startedAt: "2026-12-13T09:30:00Z", id: 9 } });
    assert.deepEqual(query(filtered.url()), { limit: "5", status: "completed", before_started_at: "2026-12-13T09:30:00Z", before_id: "9" });
  });

  it("accepts every real status and refuses anything else before any request", () => {
    const { stub } = stubFetch(() => json(page));
    for (const status of ["in_progress", "completed", "abandoned"] as const) assert.doesNotThrow(() => getSessionHistory({ status }));
    const calls = stub.mock.callCount();
    assert.throws(() => getSessionHistory({ status: "done" as never }), RangeError);
    assert.throws(() => getSessionHistory({ status: "COMPLETED" as never }), RangeError);
    assert.equal(stub.mock.callCount(), calls);
  });
});
