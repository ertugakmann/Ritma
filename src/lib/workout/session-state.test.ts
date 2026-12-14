import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { SessionExerciseResponse, WorkoutSessionResponse } from "../../types/workouts.ts";
import { countCompletedExercises, countSets, elapsedSeconds, formatClock, sortedExercises, withEntryAdded, withEntryRemoved, withEntryReplaced } from "./session-state.ts";

const entry = (id: number, position: number, extra: Partial<SessionExerciseResponse> = {}): SessionExerciseResponse => ({
  id, position, exercise_id: id, name: `E${id}`, completed: false, target_sets: null, target_reps: null, target_weight: null, sets: [], ...extra,
});
const session = (exercises: SessionExerciseResponse[]): WorkoutSessionResponse => ({
  id: 1, status: "in_progress", title: null, started_at: "2026-12-15T09:00:00Z", completed_at: null, local_date: "2026-12-15",
  duration_seconds: 0, programme_id: null, programme_day_id: null, exercises,
});

describe("session state updates", () => {
  it("orders by position, keeping given order for ties", () => {
    assert.deepEqual(sortedExercises([entry(3, 2), entry(1, 0), entry(2, 0)]).map((e) => e.id), [1, 2, 3]);
  });

  it("replaces one entry with the server's version", () => {
    const next = withEntryReplaced(session([entry(1, 0), entry(2, 1)]), entry(2, 1, { completed: true }));
    assert.deepEqual(next.exercises.map((e) => e.completed), [false, true]);
  });

  it("appends an added entry last, and never duplicates an id", () => {
    const base = session([entry(1, 0), entry(2, 1)]);
    assert.deepEqual(withEntryAdded(base, entry(3, 2)).exercises.map((e) => e.id), [1, 2, 3]);
    assert.equal(withEntryAdded(withEntryAdded(base, entry(3, 2)), entry(3, 2)).exercises.length, 3);
  });

  it("allows the same exercise twice as two entries", () => {
    const next = withEntryAdded(session([entry(1, 0, { exercise_id: 9 })]), entry(2, 1, { exercise_id: 9 }));
    assert.deepEqual(next.exercises.map((e) => [e.id, e.exercise_id]), [[1, 9], [2, 9]]);
  });

  it("removes an entry and renumbers positions 0..n-1 like the server", () => {
    const next = withEntryRemoved(session([entry(1, 0), entry(2, 1), entry(3, 2)]), 2);
    assert.deepEqual(next.exercises.map((e) => [e.id, e.position]), [[1, 0], [3, 1]]);
    assert.deepEqual(withEntryRemoved(session([entry(1, 0)]), 1).exercises, []);
  });

  it("leaves the input alone and counts sets and completed entries", () => {
    const base = session([entry(1, 0, { completed: true, sets: [{ set_number: 1, reps: 5, weight: null }] }), entry(2, 1)]);
    const copy = JSON.parse(JSON.stringify(base));
    withEntryRemoved(base, 1);
    assert.deepEqual(base, copy);
    assert.equal(countSets(base), 1);
    assert.equal(countCompletedExercises(base), 1);
  });
});

describe("elapsed time", () => {
  it("adds the time since the fetch to the server's duration, never going negative", () => {
    assert.equal(elapsedSeconds(60, 1_000, 1_000), 60);
    assert.equal(elapsedSeconds(60, 1_000, 11_500), 70);
    assert.equal(elapsedSeconds(0, 5_000, 1_000), 0); // clock stepped back
  });

  it("formats as m:ss and h:mm:ss", () => {
    assert.deepEqual([0, 5, 75, 600, 3599, 3600, 3725].map(formatClock), ["0:00", "0:05", "1:15", "10:00", "59:59", "1:00:00", "1:02:05"]);
    assert.equal(formatClock(-4), "0:00");
  });
});
