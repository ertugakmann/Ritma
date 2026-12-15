import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { PlannedExerciseResponse, ProgrammeDayResponse } from "../../types/workouts.ts";
import {
  addExercise, addExerciseId, addTrainingDay, dayNameId, draftFromSchedule, emptyWeek, exerciseFieldId, firstInvalidId,
  isDirty, moveExercise, parseRestInput, parseSetsInput, parseTargetRepsInput, parseTargetWeightInput, removeExercise,
  removeTrainingDay, setDayName, setExerciseField, trimDecimalZeros, validateWeek,
} from "./editor.ts";
import type { DraftWeek } from "./editor.ts";

let id = 1;
const planned = (exerciseId: number, name: string, over: Partial<PlannedExerciseResponse> = {}): PlannedExerciseResponse => ({
  id: id++, position: 0, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: null,
  exercise: { id: exerciseId, name, muscle_group: null, equipment: null, is_shared: true }, ...over,
});
const day = (day_of_week: number, name: string, exercises: PlannedExerciseResponse[] = []): ProgrammeDayResponse => ({
  id: id++, day_of_week, name, exercises,
});
const bench = { id: 5, name: "Bench Press" };
const squat = { id: 6, name: "Squat" };
const row = { id: 7, name: "Barbell Row" };

/** Monday "Push" with Bench, Squat and Row, all at their defaults. */
function sample(): DraftWeek {
  let week = addTrainingDay(emptyWeek(), 0, "Push");
  week = addExercise(week, 0, bench);
  week = addExercise(week, 0, squat);
  return addExercise(week, 0, row);
}
const keys = (week: DraftWeek, weekday: number) => week[weekday]!.exercises.map((e) => e.key);
const ids = (week: DraftWeek, weekday: number) => week[weekday]!.exercises.map((e) => e.exerciseId);

function requestOf(week: DraftWeek) {
  const result = validateWeek(week);
  assert.ok(result.ok, JSON.stringify(result));
  return result.request;
}

describe("the week and its weekday mapping", () => {
  it("is seven rest days, Monday first", () => {
    const week = emptyWeek();
    assert.equal(week.length, 7);
    assert.ok(week.every((d) => d === null));
  });

  it("keeps the backend's numbers: Monday is 0 and Sunday is 6", () => {
    let week = addTrainingDay(emptyWeek(), 6, "Long run");
    week = addTrainingDay(week, 0, "Push");
    week = addExercise(addExercise(week, 0, bench), 6, squat);
    const { days } = requestOf(week);
    assert.deepEqual(days.map((d) => [d.day_of_week, d.name]), [[0, "Push"], [6, "Long run"]]);
  });

  it("sends days in weekday order whatever order they were added in", () => {
    let week = emptyWeek();
    for (const weekday of [4, 1, 6, 0]) week = addExercise(addTrainingDay(week, weekday, `D${weekday}`), weekday, bench);
    assert.deepEqual(requestOf(week).days.map((d) => d.day_of_week), [0, 1, 4, 6]);
  });

  it("leaves weekdays without a training day out of the request: they are rest days", () => {
    const { days } = requestOf(sample());
    assert.equal(days.length, 1);
    assert.deepEqual(days.map((d) => d.day_of_week), [0]);
  });

  it("an all-rest week is a valid request that clears the schedule", () => {
    assert.deepEqual(requestOf(emptyWeek()), { days: [] });
  });

  it("rejects a weekday outside 0-6 instead of writing to a wrong day", () => {
    for (const weekday of [-1, 7, 1.5]) assert.throws(() => addTrainingDay(emptyWeek(), weekday), RangeError);
  });

  it("adding a day that already trains changes nothing; removing it makes it a rest day again", () => {
    const week = sample();
    assert.equal(addTrainingDay(week, 0), week);
    const removed = removeTrainingDay(week, 0);
    assert.equal(removed[0], null);
    assert.deepEqual(requestOf(removed), { days: [] });
  });

  it("can't edit a rest day", () => {
    assert.throws(() => addExercise(emptyWeek(), 2, bench), RangeError);
    assert.throws(() => setDayName(emptyWeek(), 2, "x"), RangeError);
  });

  it("does not change the week it is given", () => {
    const week = sample();
    const before = JSON.stringify(week);
    moveExercise(week, 0, keys(week, 0)[0], 1);
    removeExercise(week, 0, keys(week, 0)[0]);
    setExerciseField(week, 0, keys(week, 0)[0], "sets", "9");
    setDayName(week, 0, "Pull");
    removeTrainingDay(week, 0);
    assert.equal(JSON.stringify(week), before);
  });
});

describe("loading a saved schedule", () => {
  it("places days by weekday and the rest as rest days", () => {
    const week = draftFromSchedule([day(4, "Fri", [planned(5, "Bench")]), day(0, "Mon", [planned(5, "Bench")])]);
    assert.deepEqual(week.map((d) => d?.name ?? null), ["Mon", null, null, null, "Fri", null, null]);
  });

  it("orders exercises by position, with a stable sort for equal positions", () => {
    const week = draftFromSchedule([
      day(0, "Push", [planned(1, "C", { position: 2 }), planned(2, "A", { position: 0 }), planned(3, "B", { position: 1 }), planned(4, "A2", { position: 0 })]),
    ]);
    assert.deepEqual(week[0]!.exercises.map((e) => e.name), ["A", "A2", "B", "C"]);
  });

  it("shows weights without trailing zeros, as text: 62.50 -> 62.5, 60.00 -> 60", () => {
    const week = draftFromSchedule([
      day(0, "Push", [planned(1, "A", { target_weight: "62.50" }), planned(2, "B", { target_weight: "60.00" }), planned(3, "C", { target_weight: "0.25" }), planned(4, "D", { target_weight: null })]),
    ]);
    assert.deepEqual(week[0]!.exercises.map((e) => e.weight), ["62.5", "60", "0.25", ""]);
  });

  it("keeps optional values blank and rest 0 as 0", () => {
    const week = draftFromSchedule([day(0, "Push", [planned(1, "A", { rest_seconds: 0 }), planned(2, "B", { rest_seconds: null })])]);
    assert.deepEqual(week[0]!.exercises.map((e) => e.rest), ["0", ""]);
  });

  it("rejects a weekday outside 0-6, a repeated one, or a malformed number", () => {
    assert.throws(() => draftFromSchedule([day(7, "x")]), RangeError);
    assert.throws(() => draftFromSchedule([day(2, "a"), day(2, "b")]), RangeError);
    assert.throws(() => draftFromSchedule([day(0, "a", [planned(1, "A", { target_sets: 2.5 })])]), RangeError);
    assert.throws(() => draftFromSchedule([day(0, "a", [planned(1, "A", { target_weight: "1e3" })])]));
  });

  it("a saved schedule loaded and sent back unchanged is not dirty and sends the same values", () => {
    const saved = draftFromSchedule([
      day(1, "Pull", [planned(5, "Row", { position: 0, target_sets: 4, target_reps: 10, target_weight: "62.50", rest_seconds: 90 })]),
    ]);
    assert.equal(isDirty(saved, saved), false);
    assert.deepEqual(requestOf(saved), {
      days: [{ day_of_week: 1, name: "Pull", exercises: [{ exercise_id: 5, target_sets: 4, target_reps: 10, target_weight: "62.5", rest_seconds: 90 }] }],
    });
  });
});

describe("exercise order", () => {
  it("new exercises are appended and sent in that order", () => {
    assert.deepEqual(requestOf(sample()).days[0].exercises.map((e) => e.exercise_id), [5, 6, 7]);
  });

  it("moves an exercise up or down and sends the new order", () => {
    let week = sample();
    week = moveExercise(week, 0, keys(week, 0)[2], -1); // Row above Squat
    assert.deepEqual(ids(week, 0), [5, 7, 6]);
    week = moveExercise(week, 0, keys(week, 0)[0], 1); // Bench below Row
    assert.deepEqual(ids(week, 0), [7, 5, 6]);
    assert.deepEqual(requestOf(week).days[0].exercises.map((e) => e.exercise_id), [7, 5, 6]);
  });

  it("keeps a row's key, and its typed values, when it moves", () => {
    let week = sample();
    const [first] = keys(week, 0);
    week = setExerciseField(week, 0, first, "weight", "62.5");
    week = moveExercise(week, 0, first, 1);
    const moved = week[0]!.exercises[1];
    assert.equal(moved.key, first);
    assert.equal(moved.weight, "62.5");
  });

  it("does nothing at either end", () => {
    const week = sample();
    assert.deepEqual(ids(moveExercise(week, 0, keys(week, 0)[0], -1), 0), [5, 6, 7]);
    assert.deepEqual(ids(moveExercise(week, 0, keys(week, 0)[2], 1), 0), [5, 6, 7]);
    assert.deepEqual(ids(moveExercise(week, 0, "no-such-row", 1), 0), [5, 6, 7]);
  });

  it("removing an exercise keeps the order of the others", () => {
    const week = sample();
    assert.deepEqual(ids(removeExercise(week, 0, keys(week, 0)[1]), 0), [5, 7]);
  });

  it("allows the same exercise twice in a day, as the backend does", () => {
    let week = sample();
    week = addExercise(week, 0, bench);
    assert.deepEqual(ids(week, 0), [5, 6, 7, 5]);
    assert.equal(new Set(keys(week, 0)).size, 4);
    assert.equal(validateWeek(week).ok, true);
  });

  it("refuses a 31st exercise in a day", () => {
    let week = addTrainingDay(emptyWeek(), 2, "Big");
    for (let i = 0; i < 30; i++) week = addExercise(week, 2, bench);
    assert.equal(week[2]!.exercises.length, 30);
    assert.equal(requestOf(week).days[0].exercises.length, 30);
    assert.throws(() => addExercise(week, 2, bench), RangeError);
  });

  it("order alone makes the draft dirty", () => {
    const week = sample();
    assert.equal(isDirty(moveExercise(week, 0, keys(week, 0)[0], 1), week), true);
  });
});

describe("exercise target validation", () => {
  it("accepts the documented limits: sets 1-20, reps 1-100, rest 0-3600, weight 0-9999.99", () => {
    assert.deepEqual(parseSetsInput("1"), { ok: true, value: 1 });
    assert.deepEqual(parseSetsInput("20"), { ok: true, value: 20 });
    assert.deepEqual(parseTargetRepsInput("1"), { ok: true, value: 1 });
    assert.deepEqual(parseTargetRepsInput("100"), { ok: true, value: 100 });
    assert.deepEqual(parseRestInput("0"), { ok: true, value: 0 });
    assert.deepEqual(parseRestInput("3600"), { ok: true, value: 3600 });
    assert.deepEqual(parseTargetWeightInput("0"), { ok: true, value: "0" });
    assert.deepEqual(parseTargetWeightInput("9999.99"), { ok: true, value: "9999.99" });
  });

  it("refuses values just outside the limits", () => {
    for (const bad of ["0", "21", "-1", ""]) assert.equal(parseSetsInput(bad).ok, false, `sets ${bad}`);
    for (const bad of ["0", "101", ""]) assert.equal(parseTargetRepsInput(bad).ok, false, `reps ${bad}`);
    assert.equal(parseRestInput("3601").ok, false);
    assert.equal(parseTargetWeightInput("10000").ok, false);
    assert.equal(parseTargetWeightInput("10000.5").ok, false);
    assert.equal(parseTargetWeightInput("-1").ok, false);
  });

  it("requires whole numbers: no decimals, exponents, signs or text", () => {
    for (const bad of ["3.5", "1e1", "+3", "three", "3 sets", "0x10"]) {
      assert.equal(parseSetsInput(bad).ok, false, `sets ${bad}`);
      assert.equal(parseTargetRepsInput(bad).ok, false, `reps ${bad}`);
      assert.equal(parseRestInput(bad).ok, false, `rest ${bad}`);
    }
  });

  it("sets and reps are required; weight and rest are optional and blank means none", () => {
    assert.equal(parseSetsInput("  ").ok, false);
    assert.equal(parseTargetRepsInput("").ok, false);
    assert.deepEqual(parseRestInput("   "), { ok: true, value: null });
    assert.deepEqual(parseTargetWeightInput(""), { ok: true, value: null });
  });

  it("tells a rest of 0 apart from no rest", () => {
    assert.deepEqual(parseRestInput("0"), { ok: true, value: 0 });
    assert.deepEqual(parseRestInput(""), { ok: true, value: null });
  });

  it("reports each wrong field on its own row, by row key and weekday, and builds no request", () => {
    let week = sample();
    const [a, , c] = keys(week, 0);
    week = setExerciseField(week, 0, a, "sets", "0");
    week = setExerciseField(week, 0, a, "weight", "1.234");
    week = setExerciseField(week, 0, c, "reps", "abc");
    week = setExerciseField(week, 0, c, "rest", "5000");
    const result = validateWeek(week);
    assert.equal(result.ok, false);
    if (result.ok) return;
    assert.equal(result.errors.count, 4);
    assert.deepEqual(Object.keys(result.errors.days[0].items).sort(), [a, c].sort());
    assert.ok(result.errors.days[0].items[a].sets);
    assert.match(result.errors.days[0].items[a].weight!, /two decimals/);
    assert.ok(result.errors.days[0].items[c].reps);
    assert.ok(result.errors.days[0].items[c].rest);
  });

  it("refuses a training day with no exercises as incomplete", () => {
    const week = addTrainingDay(emptyWeek(), 3, "Empty");
    const result = validateWeek(week);
    assert.equal(result.ok, false);
    if (!result.ok) assert.ok(result.errors.days[3].exercises);
  });

  it("validates the day name like the backend: required, at most 100 characters, cleaned", () => {
    let week = sample();
    assert.equal(validateWeek(setDayName(week, 0, "   ")).ok, false);
    assert.equal(validateWeek(setDayName(week, 0, "a".repeat(101))).ok, false);
    week = setDayName(week, 0, "  Upper   body ");
    assert.equal(requestOf(week).days[0].name, "Upper body");
  });

  it("one bad day does not hide a good one, and a valid day is not sent when another is invalid", () => {
    let week = sample();
    week = addExercise(addTrainingDay(week, 2, "Legs"), 2, squat);
    week = setExerciseField(week, 2, keys(week, 2)[0], "sets", "99");
    const result = validateWeek(week);
    assert.equal(result.ok, false);
    if (!result.ok) assert.deepEqual(Object.keys(result.errors.days), ["2"]);
  });
});

describe("decimal weights", () => {
  const weightOf = (text: string) => {
    let week = sample();
    week = setExerciseField(week, 0, keys(week, 0)[0], "weight", text);
    return requestOf(week).days[0].exercises[0].target_weight;
  };

  it("sends exactly the digits typed, as a string", () => {
    assert.equal(weightOf("62.5"), "62.5");
    assert.equal(weightOf("62.25"), "62.25");
    assert.equal(weightOf("0.1"), "0.1");
    assert.equal(weightOf("100"), "100");
    assert.equal(weightOf("9999.99"), "9999.99");
  });

  it("accepts a decimal comma and strips only leading zeros", () => {
    assert.equal(weightOf("62,5"), "62.5");
    assert.equal(weightOf("007.50"), "7.50");
    assert.equal(weightOf("0"), "0");
  });

  it("does not round: three decimals are an error, not 62.35", () => {
    let week = sample();
    week = setExerciseField(week, 0, keys(week, 0)[0], "weight", "62.345");
    const result = validateWeek(week);
    assert.equal(result.ok, false);
  });

  it("never goes through a float, so values a float cannot hold survive", () => {
    assert.equal(weightOf("1234.56"), "1234.56");
    assert.equal(weightOf("0.07"), "0.07");
    assert.equal(weightOf("8999.97"), "8999.97");
    assert.equal(typeof weightOf("62.5"), "string");
  });

  it("is null, not 0, when left blank", () => {
    assert.equal(weightOf(""), null);
    assert.equal(weightOf("   "), null);
    assert.equal(weightOf("0"), "0");
  });

  it("trimDecimalZeros drops trailing zeros without changing the value", () => {
    assert.equal(trimDecimalZeros("62.50"), "62.5");
    assert.equal(trimDecimalZeros("60.00"), "60");
    assert.equal(trimDecimalZeros("100"), "100");
    assert.equal(trimDecimalZeros("100.05"), "100.05");
    assert.equal(trimDecimalZeros("0.00"), "0");
    assert.equal(trimDecimalZeros("0.10"), "0.1");
  });
});

describe("the schedule replacement payload", () => {
  it("is the complete week in the backend's shape, with nothing extra", () => {
    let week = sample();
    week = setExerciseField(week, 0, keys(week, 0)[0], "sets", "5");
    week = setExerciseField(week, 0, keys(week, 0)[0], "reps", "5");
    week = setExerciseField(week, 0, keys(week, 0)[0], "weight", "82.5");
    week = setExerciseField(week, 0, keys(week, 0)[0], "rest", "180");
    week = setExerciseField(week, 0, keys(week, 0)[1], "rest", "0");
    const request = requestOf(addExercise(addTrainingDay(week, 4, "Legs"), 4, squat));
    assert.deepEqual(request, {
      days: [
        {
          day_of_week: 0,
          name: "Push",
          exercises: [
            { exercise_id: 5, target_sets: 5, target_reps: 5, target_weight: "82.5", rest_seconds: 180 },
            { exercise_id: 6, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: 0 },
            { exercise_id: 7, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: null },
          ],
        },
        { day_of_week: 4, name: "Legs", exercises: [{ exercise_id: 6, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: null }] },
      ],
    });
    // The row keys, display names and typed text never leak into the request.
    assert.ok(!JSON.stringify(request).includes("row-"));
    assert.ok(!JSON.stringify(request).includes("Bench"));
  });

  it("sends numbers as numbers: the backend refuses strings for sets, reps and rest", () => {
    const [planned0] = requestOf(sample()).days[0].exercises;
    assert.equal(typeof planned0.target_sets, "number");
    assert.equal(typeof planned0.target_reps, "number");
  });

  it("never exceeds seven days", () => {
    let week = emptyWeek();
    for (let weekday = 0; weekday < 7; weekday++) week = addExercise(addTrainingDay(week, weekday, `D${weekday}`), weekday, bench);
    assert.equal(requestOf(week).days.length, 7);
  });
});

describe("unsaved changes", () => {
  it("is clean right after loading and dirty after any edit", () => {
    const baseline = sample();
    assert.equal(isDirty(baseline, baseline), false);
    const [k] = keys(baseline, 0);
    assert.equal(isDirty(setExerciseField(baseline, 0, k, "sets", "4"), baseline), true);
    assert.equal(isDirty(setDayName(baseline, 0, "Pull"), baseline), true);
    assert.equal(isDirty(addExercise(baseline, 0, bench), baseline), true);
    assert.equal(isDirty(removeExercise(baseline, 0, k), baseline), true);
    assert.equal(isDirty(removeTrainingDay(baseline, 0), baseline), true);
    assert.equal(isDirty(addTrainingDay(baseline, 3, "Legs"), baseline), true);
  });

  it("becomes clean again when an edit is undone", () => {
    const baseline = sample();
    const [k] = keys(baseline, 0);
    const edited = setExerciseField(baseline, 0, k, "sets", "4");
    assert.equal(isDirty(setExerciseField(edited, 0, k, "sets", "3"), baseline), false);
    const moved = moveExercise(baseline, 0, k, 1);
    assert.equal(isDirty(moveExercise(moved, 0, k, -1), baseline), false);
  });

  it("ignores stray whitespace around values but not a real change", () => {
    const baseline = sample();
    const [k] = keys(baseline, 0);
    assert.equal(isDirty(setExerciseField(baseline, 0, k, "sets", " 3 "), baseline), false);
    assert.equal(isDirty(setExerciseField(baseline, 0, k, "weight", "1"), baseline), true);
  });

  it("compares content, not row keys: a reload of the same schedule is not a change", () => {
    const days = [day(0, "Push", [planned(5, "Bench", { target_weight: "60.00" })])];
    assert.equal(isDirty(draftFromSchedule(days), draftFromSchedule(days)), false);
  });
});

describe("focusing the first problem", () => {
  it("points at the first wrong control in reading order", () => {
    let week = addExercise(addTrainingDay(sample(), 2, "Legs"), 2, squat);
    week = setExerciseField(week, 2, keys(week, 2)[0], "reps", "0");
    week = setExerciseField(week, 0, keys(week, 0)[1], "weight", "x");
    const result = validateWeek(week);
    assert.ok(!result.ok);
    assert.equal(firstInvalidId(week, result.errors), exerciseFieldId(keys(week, 0)[1], "weight"));
  });

  it("points at the day name, or at the add button for an empty day", () => {
    const named = setDayName(sample(), 0, "");
    const a = validateWeek(named);
    assert.ok(!a.ok);
    assert.equal(firstInvalidId(named, a.errors), dayNameId(0));
    const empty = addTrainingDay(emptyWeek(), 5, "Empty");
    const b = validateWeek(empty);
    assert.ok(!b.ok);
    assert.equal(firstInvalidId(empty, b.errors), addExerciseId(5));
  });
});
