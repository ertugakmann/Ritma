import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ExerciseResponse } from "../../types/workouts.ts";
import { ApiError } from "./client.ts";
import { MAX_SEARCH_LENGTH, listExercises } from "./exercises.ts";
import { installApiTestEnv, json, query, stubFetch } from "./test-support.ts";

installApiTestEnv();

const exercises: ExerciseResponse[] = [
  { id: 1, name: "Back Squat", muscle_group: "legs", equipment: null, is_shared: true },
  { id: 2, name: "My Curl", muscle_group: null, equipment: "Dumbbell", is_shared: false },
];

describe("listExercises", () => {
  it("calls GET /exercises with no query by default", async () => {
    const { url, init } = stubFetch(() => json(exercises));
    assert.deepEqual(await listExercises(), exercises);
    assert.equal(url().origin + url().pathname, "http://localhost:8000/exercises");
    assert.equal(url().search, "");
    assert.equal(init().method, "GET");
    assert.equal(init().credentials, "include");
  });

  it("sends q, trimmed and URL-encoded", async () => {
    const { url } = stubFetch(() => json([]));
    await listExercises({ q: "  bench & press 100% " });
    assert.deepEqual(query(url()), { q: "bench & press 100%" });
    assert.match(String(url()), /q=bench\+%26\+press\+100%25/);
  });

  it("leaves out a blank or missing q", async () => {
    const { url } = stubFetch(() => json([]));
    await listExercises({ q: "   " });
    await listExercises({ q: "" });
    await listExercises({ q: undefined });
    for (const n of [0, 1, 2]) assert.equal(url(n).search, "");
  });

  it("accepts a search of exactly the maximum length and rejects one more", async () => {
    const { stub, url } = stubFetch(() => json([]));
    await listExercises({ q: "a".repeat(MAX_SEARCH_LENGTH) });
    assert.equal(url().searchParams.get("q")?.length, MAX_SEARCH_LENGTH);
    assert.throws(() => listExercises({ q: "a".repeat(MAX_SEARCH_LENGTH + 1) }), RangeError);
    assert.equal(stub.mock.callCount(), 1);
  });

  it("counts characters like the backend, so an emoji is one", async () => {
    const { url } = stubFetch(() => json([]));
    await listExercises({ q: "💪".repeat(MAX_SEARCH_LENGTH) }); // 200 UTF-16 units, 100 characters
    assert.ok(url().searchParams.get("q"));
    assert.throws(() => listExercises({ q: "💪".repeat(MAX_SEARCH_LENGTH + 1) }), RangeError);
  });

  it("propagates a 422 with its field error", async () => {
    stubFetch(() => json({ detail: [{ loc: ["query", "q"], msg: "Must be at most 100 characters", type: "value_error" }] }, 422));
    await assert.rejects(listExercises({ q: "x" }), (e: unknown) => {
      assert.ok(e instanceof ApiError);
      assert.deepEqual(e.fieldErrors, [{ field: "q", message: "Must be at most 100 characters" }]);
      return true;
    });
  });
});
