import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ProgrammeDetailResponse, ProgrammeResponse } from "../../types/workouts.ts";
import { ApiError } from "./client.ts";
import { getProgramme, listProgrammes } from "./programmes.ts";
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
