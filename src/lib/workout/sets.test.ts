import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { WorkoutSetResponse } from "../../types/workouts.ts";
import { parseRepsInput, parseWeightInput, withSetAdded, withSetEdited, withSetRemoved } from "./sets.ts";

const set = (set_number: number, reps: number, weight: string | null): WorkoutSetResponse => ({ set_number, reps, weight });

describe("parseRepsInput", () => {
  it("accepts whole numbers 0-100, with surrounding spaces", () => {
    for (const [text, value] of [["8", 8], [" 12 ", 12], ["0", 0], ["100", 100], ["007", 7]] as const) {
      assert.deepEqual(parseRepsInput(text), { ok: true, value });
    }
  });

  it("refuses blank, decimals, negatives, text and anything above 100", () => {
    for (const text of ["", "  ", "8.5", "-1", "abc", "1e2", "101", "1000", "٣"]) {
      assert.equal(parseRepsInput(text).ok, false, text);
    }
  });
});

describe("parseWeightInput", () => {
  it("treats blank as null (bodyweight / not recorded), never 0", () => {
    assert.deepEqual(parseWeightInput(""), { ok: true, value: null });
    assert.deepEqual(parseWeightInput("   "), { ok: true, value: null });
  });

  it("keeps the typed decimal exactly, as a string", () => {
    for (const [text, value] of [["62.5", "62.5"], ["62.50", "62.50"], ["0.1", "0.1"], ["0.25", "0.25"], ["100", "100"],
      ["9999.99", "9999.99"], ["0", "0"], ["0.00", "0.00"], ["007.5", "7.5"], ["62,5", "62.5"], [" 80 ", "80"]] as const) {
      assert.deepEqual(parseWeightInput(text), { ok: true, value }, text);
    }
  });

  it("never rounds: more than two decimals is refused", () => {
    const result = parseWeightInput("62.505");
    assert.deepEqual(result, { ok: false, message: "Use at most two decimals." });
    assert.equal(parseWeightInput("0.001").ok, false);
  });

  it("refuses values the backend would, and non-numbers", () => {
    for (const text of ["10000", "12345", "-5", "abc", "1e3", "1.", ".5", "1.2.3", "6 2", "NaN", "Infinity", "1,000.5"]) {
      assert.equal(parseWeightInput(text).ok, false, text);
    }
  });
});

describe("building the full sets list", () => {
  const logged = [set(1, 8, "60.00"), set(2, 8, null), set(3, 6, "62.50")];

  it("adds at the end and keeps every existing set exactly, including nulls and decimal strings", () => {
    assert.deepEqual(withSetAdded(logged, { reps: 5, weight: "65" }), [
      { reps: 8, weight: "60.00" }, { reps: 8, weight: null }, { reps: 6, weight: "62.50" }, { reps: 5, weight: "65" },
    ]);
    assert.deepEqual(withSetAdded([], { reps: 5, weight: null }), [{ reps: 5, weight: null }]);
  });

  it("refuses a 21st set instead of dropping or sending it", () => {
    const twenty = Array.from({ length: 20 }, (_, i) => set(i + 1, 5, null));
    assert.throws(() => withSetAdded(twenty, { reps: 5, weight: null }), RangeError);
  });

  it("edits one set by its number and leaves the others as the server sent them", () => {
    assert.deepEqual(withSetEdited(logged, 2, { reps: 10, weight: "40" }), [
      { reps: 8, weight: "60.00" }, { reps: 10, weight: "40" }, { reps: 6, weight: "62.50" },
    ]);
    assert.throws(() => withSetEdited(logged, 9, { reps: 1, weight: null }), RangeError);
  });

  it("removes one set and keeps the rest in order; removing the last one gives an empty list", () => {
    assert.deepEqual(withSetRemoved(logged, 2), [{ reps: 8, weight: "60.00" }, { reps: 6, weight: "62.50" }]);
    assert.deepEqual(withSetRemoved([set(1, 5, null)], 1), []);
    assert.throws(() => withSetRemoved(logged, 4), RangeError);
  });

  it("does not change its input", () => {
    const copy = JSON.parse(JSON.stringify(logged));
    withSetAdded(logged, { reps: 1, weight: null });
    withSetEdited(logged, 1, { reps: 1, weight: null });
    withSetRemoved(logged, 1);
    assert.deepEqual(logged, copy);
  });
});
