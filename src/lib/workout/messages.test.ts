import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "../api/client.ts";
import { createLock } from "./lock.ts";
import { describeMutationError, endedHeading, isAlreadyActive } from "./messages.ts";
import { startWorkout } from "./start.ts";
import type { WorkoutSessionResponse } from "../../types/workouts.ts";

const http = (status: number, extra: { detail?: string; fieldErrors?: { field: string; message: string }[] } = {}) =>
  new ApiError({ kind: "http", status, ...extra });

describe("describeMutationError", () => {
  it("409 means the workout ended: resync and stop offering changes", () => {
    assert.deepEqual(describeMutationError(http(409, { detail: "This workout session has ended." })),
      { message: "This workout has already ended, so it can no longer be changed.", resync: true, ended: true });
  });

  it("409 for the exercise limit is not 'ended'", () => {
    const f = describeMutationError(http(409, { detail: "A workout session can hold at most 50 exercises." }));
    assert.deepEqual([f.ended, f.resync, f.message], [false, false, "A workout can hold at most 50 exercises."]);
  });

  it("404 resyncs without claiming the session ended", () => {
    const f = describeMutationError(http(404));
    assert.deepEqual([f.resync, f.ended], [true, false]);
  });

  it("422 names the field when the backend does", () => {
    assert.match(describeMutationError(http(422, { fieldErrors: [{ field: "sets.0.weight", message: "x" }] })).message, /weight/);
    assert.match(describeMutationError(http(422, { fieldErrors: [{ field: "sets.2.reps", message: "x" }] })).message, /reps/);
    assert.match(describeMutationError(http(422, { fieldErrors: [{ field: "exercise_id", message: "x" }] })).message, /exercise/);
    assert.match(describeMutationError(http(422)).message, /not valid/);
  });

  it("401, network errors and unknown errors get fixed sentences and no resync", () => {
    assert.match(describeMutationError(http(401)).message, /sign in/);
    const net = describeMutationError(new ApiError({ kind: "network", status: null }));
    assert.deepEqual([net.resync, net.ended], [false, false]);
    assert.match(net.message, /could not reach/i);
    assert.match(describeMutationError(new Error("boom")).message, /went wrong/);
    assert.ok(!describeMutationError(http(500, { detail: "SECRET" })).message.includes("SECRET"));
  });

  it("isAlreadyActive is true only for an HTTP 409", () => {
    assert.equal(isAlreadyActive(http(409)), true);
    assert.equal(isAlreadyActive(http(422)), false);
    assert.equal(isAlreadyActive(new Error("x")), false);
  });
});

describe("startWorkout", () => {
  const started = { id: 4 } as WorkoutSessionResponse;

  it("starts a scheduled and a manual session with the right day", async () => {
    const calls: (number | null)[] = [];
    const start = async (day: number | null) => (calls.push(day), started);
    assert.deepEqual(await startWorkout(start, 10), { kind: "started", session: started });
    assert.deepEqual(await startWorkout(start, null), { kind: "started", session: started });
    assert.deepEqual(calls, [10, null]);
  });

  it("turns 'already active' into a resume instead of an error", async () => {
    assert.deepEqual(await startWorkout(async () => { throw http(409, { detail: "A workout session is already active." }); }, 10), { kind: "resume" });
  });

  it("reports other failures without claiming anything started", async () => {
    const result = await startWorkout(async () => { throw http(422, { fieldErrors: [{ field: "programme_day_id", message: "x" }] }); }, 10);
    assert.equal(result.kind, "failed");
    if (result.kind === "failed") assert.match(result.failure.message, /programme day/);
    const net = await startWorkout(async () => { throw new ApiError({ kind: "network", status: null }); }, null);
    assert.equal(net.kind, "failed");
  });
});

describe("createLock", () => {
  it("runs one action at a time: a second call while busy does nothing", async () => {
    const lock = createLock();
    let release!: () => void;
    let runs = 0;
    const first = lock.run(() => new Promise<string>((resolve) => { runs++; release = () => resolve("done"); }));
    assert.equal(lock.busy, true);
    assert.equal(await lock.run(async () => { runs++; return "second"; }), undefined);
    release();
    assert.equal(await first, "done");
    assert.equal(runs, 1);
    assert.equal(lock.busy, false);
  });

  it("releases the lock when the action throws, and rethrows", async () => {
    const lock = createLock();
    await assert.rejects(lock.run(async () => { throw new Error("nope"); }), /nope/);
    assert.equal(lock.busy, false);
    assert.equal(await lock.run(async () => 1), 1);
  });
});

describe("endedHeading", () => {
  it("says how the workout ended when the server told us, and nothing more otherwise", () => {
    assert.equal(endedHeading("completed"), "This workout was completed");
    assert.equal(endedHeading("abandoned"), "This workout was abandoned");
    assert.equal(endedHeading(null), "This workout has ended");
    assert.equal(endedHeading("in_progress"), "This workout has ended");
  });
});
