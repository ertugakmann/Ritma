import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ProgrammeDetailResponse, ProgrammeResponse, ScheduleInput } from "../../types/workouts.ts";
import { ApiError } from "./client.ts";
import {
  activateProgramme,
  archiveProgramme,
  createProgramme,
  deleteProgramme,
  getProgramme,
  listProgrammes,
  renameProgramme,
  replaceSchedule,
} from "./programmes.ts";
import { installApiTestEnv, json, stubFetch } from "./test-support.ts";

installApiTestEnv();

const summary: ProgrammeResponse = {
  id: 3, name: "Push Pull Legs", status: "active", created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-10T09:00:00.123456Z",
};

describe("listProgrammes", () => {
  it("calls GET /programmes with the session cookie and no query", async () => {
    const { url, init } = stubFetch(() => json([summary]));
    assert.deepEqual(await listProgrammes(), [summary]);
    assert.equal(url().origin + url().pathname, "http://localhost:8000/programmes");
    assert.equal(url().search, "");
    assert.equal(init().method, "GET");
    assert.equal(init().credentials, "include");
  });

  it("returns an empty list as is", async () => {
    stubFetch(() => json([]));
    assert.deepEqual(await listProgrammes(), []);
  });

  it("passes the abort signal through", async () => {
    const { init } = stubFetch(() => json([]));
    await listProgrammes({ signal: new AbortController().signal });
    assert.ok(init().signal);
  });

  it("propagates HTTP and network failures as ApiError", async () => {
    stubFetch(() => json({ detail: "Not authenticated" }, 401));
    await assert.rejects(listProgrammes(), (e: unknown) => e instanceof ApiError && e.kind === "http" && e.status === 401);
    globalThis.fetch = (async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    await assert.rejects(listProgrammes(), (e: unknown) => e instanceof ApiError && e.kind === "network");
  });
});

describe("getProgramme", () => {
  it("puts the numeric id in the path", async () => {
    const detail: ProgrammeDetailResponse = {
      ...summary,
      days: [{
        id: 10, day_of_week: 0, name: "Push",
        exercises: [{
          id: 1, position: 0, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: null,
          exercise: { id: 5, name: "Bench Press", muscle_group: null, equipment: "Barbell", is_shared: true },
        }],
      }],
    };
    const { url, init } = stubFetch(() => json(detail));
    const result = await getProgramme(3);
    assert.equal(url().pathname, "/programmes/3");
    assert.equal(url().search, "");
    assert.equal(init().credentials, "include");
    // Nullable fields and ids arrive exactly as the API sent them.
    assert.equal(result.days[0].exercises[0].target_weight, null);
    assert.equal(result.days[0].exercises[0].exercise.muscle_group, null);
    assert.equal(result.days[0].exercises[0].exercise.id, 5);
  });

  it("accepts the smallest and largest ids", async () => {
    const { url } = stubFetch(() => json({}));
    await getProgramme(1);
    await getProgramme(2_147_483_647);
    assert.equal(url(0).pathname, "/programmes/1");
    assert.equal(url(1).pathname, "/programmes/2147483647");
  });

  it("rejects an id outside 1..2147483647 before sending anything", async () => {
    const { stub } = stubFetch();
    for (const id of [0, -1, 1.5, Number.NaN, 2_147_483_648]) {
      await assert.rejects(async () => getProgramme(id), RangeError, String(id));
    }
    assert.equal(stub.mock.callCount(), 0);
  });

  it("propagates a 404 as ApiError", async () => {
    stubFetch(() => json({ detail: "Programme not found" }, 404));
    await assert.rejects(getProgramme(99), (e: unknown) => e instanceof ApiError && e.status === 404);
  });
});

const sent = (init: RequestInit) => JSON.parse(String(init.body));

describe("createProgramme", () => {
  it("POSTs only the name as JSON and returns the created draft", async () => {
    const created = { ...summary, id: 9, name: "Strength", status: "draft" };
    const { url, init } = stubFetch(() => json(created, 201));
    assert.deepEqual(await createProgramme("Strength"), created);
    assert.equal(url().pathname, "/programmes");
    assert.equal(init().method, "POST");
    assert.equal(init().credentials, "include");
    assert.deepEqual(sent(init()), { name: "Strength" });
  });

  it("propagates a 422 with its field errors", async () => {
    stubFetch(() => json({ detail: [{ loc: ["body", "name"], msg: "Name must be 1 to 100 characters", type: "value_error" }] }, 422));
    await assert.rejects(
      createProgramme(" "),
      (e: unknown) => e instanceof ApiError && e.status === 422 && e.fieldErrors[0].field === "name",
    );
  });
});

describe("renameProgramme", () => {
  it("PATCHes only the name", async () => {
    const { url, init } = stubFetch(() => json({ ...summary, name: "New" }));
    await renameProgramme(3, "New");
    assert.equal(url().pathname, "/programmes/3");
    assert.equal(init().method, "PATCH");
    assert.deepEqual(sent(init()), { name: "New" });
  });
});

describe("lifecycle calls", () => {
  it("activate and archive POST to their own paths without a body", async () => {
    const { url, init } = stubFetch(() => json(summary));
    await activateProgramme(4);
    await archiveProgramme(5);
    assert.equal(url(0).pathname, "/programmes/4/activate");
    assert.equal(url(1).pathname, "/programmes/5/archive");
    for (const n of [0, 1]) {
      assert.equal(init(n).method, "POST");
      assert.equal(init(n).body, undefined);
    }
  });

  it("delete sends DELETE and accepts the empty 204", async () => {
    const { url, init } = stubFetch(() => new Response(null, { status: 204 }));
    assert.equal(await deleteProgramme(6), undefined);
    assert.equal(url().pathname, "/programmes/6");
    assert.equal(init().method, "DELETE");
  });

  it("reports a 409 conflict and a 404 as ApiError, with the server's short reason", async () => {
    stubFetch(() => json({ detail: "Another programme is already active" }, 409));
    await assert.rejects(
      activateProgramme(4),
      (e: unknown) => e instanceof ApiError && e.status === 409 && e.detail === "Another programme is already active",
    );
    stubFetch(() => json({ detail: "Programme not found" }, 404));
    await assert.rejects(deleteProgramme(6), (e: unknown) => e instanceof ApiError && e.status === 404);
  });

  it("rejects an id outside 1..2147483647 before sending anything", async () => {
    const { stub } = stubFetch();
    for (const call of [activateProgramme, archiveProgramme, deleteProgramme]) {
      for (const id of [0, -1, 1.5, 2_147_483_648]) await assert.rejects(async () => call(id), RangeError);
    }
    await assert.rejects(async () => renameProgramme(0, "x"), RangeError);
    await assert.rejects(async () => replaceSchedule(0, { days: [] }), RangeError);
    assert.equal(stub.mock.callCount(), 0);
  });
});

describe("replaceSchedule", () => {
  const schedule: ScheduleInput = {
    days: [
      {
        day_of_week: 0,
        name: "Push",
        exercises: [
          { exercise_id: 5, target_sets: 3, target_reps: 8, target_weight: "62.5", rest_seconds: 90 },
          { exercise_id: 6, target_sets: 4, target_reps: 10, target_weight: null, rest_seconds: null },
        ],
      },
      { day_of_week: 4, name: "Legs", exercises: [] },
    ],
  };

  it("PUTs the complete week, keeping weights as exact strings and the exercise order", async () => {
    const { url, init } = stubFetch(() => json({ ...summary, days: [] }));
    await replaceSchedule(3, schedule);
    assert.equal(url().pathname, "/programmes/3/schedule");
    assert.equal(init().method, "PUT");
    const body = sent(init());
    assert.deepEqual(body, schedule);
    assert.equal(body.days[0].exercises[0].target_weight, "62.5");
    assert.deepEqual(body.days[0].exercises.map((e: { exercise_id: number }) => e.exercise_id), [5, 6]);
  });

  it("sends only the fields the backend knows, whatever else the caller's objects carry", async () => {
    const { init } = stubFetch(() => json({}));
    const dirty = {
      days: [{ day_of_week: 1, name: "A", id: 99, exercises: [{ exercise_id: 1, target_sets: 1, target_reps: 1, target_weight: null, rest_seconds: null, position: 3 }] }],
    } as unknown as ScheduleInput;
    await replaceSchedule(3, dirty);
    assert.deepEqual(Object.keys(sent(init()).days[0]).sort(), ["day_of_week", "exercises", "name"]);
    assert.deepEqual(Object.keys(sent(init()).days[0].exercises[0]).sort(), ["exercise_id", "rest_seconds", "target_reps", "target_sets", "target_weight"]);
  });

  it("sends an empty list to clear the schedule", async () => {
    const { init } = stubFetch(() => json({}));
    await replaceSchedule(3, { days: [] });
    assert.deepEqual(sent(init()), { days: [] });
  });

  it("refuses more than 7 days or 30 exercises in a day before sending", async () => {
    const { stub } = stubFetch();
    const day = (n: number) => ({ day_of_week: n % 7, name: "x", exercises: [] });
    await assert.rejects(async () => replaceSchedule(3, { days: Array.from({ length: 8 }, (_, i) => day(i)) }), RangeError);
    const exercise = { exercise_id: 1, target_sets: 1, target_reps: 1, target_weight: null, rest_seconds: null };
    await assert.rejects(
      async () => replaceSchedule(3, { days: [{ day_of_week: 0, name: "x", exercises: Array.from({ length: 31 }, () => exercise) }] }),
      RangeError,
    );
    assert.equal(stub.mock.callCount(), 0);
  });

  it("reports a 409 for an archived programme and a 422 for an unknown exercise", async () => {
    stubFetch(() => json({ detail: "Archived programmes cannot be edited" }, 409));
    await assert.rejects(replaceSchedule(3, schedule), (e: unknown) => e instanceof ApiError && e.status === 409);
    stubFetch(() => json({ detail: [{ loc: ["body", "days", 0, "exercises", 0, "exercise_id"], msg: "Unknown exercise", type: "value_error" }] }, 422));
    await assert.rejects(
      replaceSchedule(3, schedule),
      (e: unknown) => e instanceof ApiError && e.status === 422 && e.fieldErrors[0].field === "exercise_id",
    );
  });
});
