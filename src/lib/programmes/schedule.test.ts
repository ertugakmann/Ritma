import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { PlannedExerciseResponse, ProgrammeDayResponse } from "../../types/workouts.ts";
import { buildWeekSchedule, formatRest } from "./schedule.ts";

let id = 1;
const planned = (name: string, over: Partial<PlannedExerciseResponse> = {}): PlannedExerciseResponse => ({
  id: id++, position: 0, target_sets: 3, target_reps: 8, target_weight: null, rest_seconds: null,
  exercise: { id: id + 100, name, muscle_group: null, equipment: null, is_shared: true }, ...over,
});
const day = (day_of_week: number, name: string, exercises: PlannedExerciseResponse[] = []): ProgrammeDayResponse => ({
  id: id++, day_of_week, name, exercises,
});

describe("formatRest", () => {
  it("formats seconds, whole minutes and mixed", () => {
    assert.equal(formatRest(45), "45 s");
    assert.equal(formatRest(59), "59 s");
    assert.equal(formatRest(60), "1 min");
    assert.equal(formatRest(90), "1 min 30 s");
    assert.equal(formatRest(120), "2 min");
    assert.equal(formatRest(3600), "60 min");
  });

  it("rejects negative and non-integer values", () => {
    for (const bad of [-1, 1.5, Number.NaN]) assert.throws(() => formatRest(bad), RangeError, String(bad));
  });
});

describe("buildWeekSchedule: the week", () => {
  it("always returns seven rows, Monday first", () => {
    const rows = buildWeekSchedule([]);
    assert.equal(rows.length, 7);
    assert.deepEqual(rows.map((r) => r.weekdayName), ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]);
    assert.deepEqual(rows.map((r) => r.weekday), [0, 1, 2, 3, 4, 5, 6]);
  });

  it("shows weekdays the programme does not list as rest days", () => {
    const rows = buildWeekSchedule([day(0, "Push"), day(3, "Legs"), day(6, "Long walk")]);
    assert.deepEqual(rows.map((r) => r.day?.name ?? null), ["Push", null, null, "Legs", null, null, "Long walk"]);
  });

  it("places days by weekday, whatever order they arrive in", () => {
    const rows = buildWeekSchedule([day(4, "Fri"), day(0, "Mon"), day(2, "Wed")]);
    assert.deepEqual(rows.filter((r) => r.day).map((r) => r.day?.name), ["Mon", "Wed", "Fri"]);
  });

  it("keeps a scheduled day that has no exercises, distinct from a rest day", () => {
    const [monday, tuesday] = buildWeekSchedule([day(0, "Mobility")]);
    assert.deepEqual(monday.day?.exercises, []);
    assert.equal(tuesday.day, null);
  });

  it("rejects a weekday outside 0-6, a repeated one, or a non-integer", () => {
    assert.throws(() => buildWeekSchedule([day(7, "x")]), RangeError);
    assert.throws(() => buildWeekSchedule([day(-1, "x")]), RangeError);
    assert.throws(() => buildWeekSchedule([day(1.5, "x")]), RangeError);
    assert.throws(() => buildWeekSchedule([day(2, "a"), day(2, "b")]), RangeError);
  });
});

describe("buildWeekSchedule: exercises", () => {
  it("orders exercises by position, not by arrival order", () => {
    const rows = buildWeekSchedule([day(0, "Push", [
      planned("Third", { position: 2 }), planned("First", { position: 0 }), planned("Second", { position: 1 }),
    ])]);
    assert.deepEqual(rows[0].day?.exercises.map((e) => e.name), ["First", "Second", "Third"]);
  });

  it("keeps the given order when positions are equal", () => {
    const rows = buildWeekSchedule([day(0, "Push", [planned("A", { position: 1 }), planned("B", { position: 1 })])]);
    assert.deepEqual(rows[0].day?.exercises.map((e) => e.name), ["A", "B"]);
  });

  it("formats sets and reps", () => {
    const [row] = buildWeekSchedule([day(0, "Push", [planned("Bench", { target_sets: 4, target_reps: 6 })])]);
    assert.equal(row.day?.exercises[0].sets, "4 × 6");
  });

  it("shows a target weight only when present, exactly as sent", () => {
    const [row] = buildWeekSchedule([day(0, "Push", [
      planned("A", { target_weight: "62.50" }), planned("B", { target_weight: "80.00" }), planned("C", { target_weight: "0.00" }), planned("D"),
    ])]);
    assert.deepEqual(row.day?.exercises.map((e) => e.weight), ["62.5 kg", "80 kg", "0 kg", null]);
  });

  it("shows rest only when it is set and not zero", () => {
    const [row] = buildWeekSchedule([day(0, "Push", [
      planned("A", { rest_seconds: 90 }), planned("B", { rest_seconds: 0 }), planned("C", { rest_seconds: null }), planned("D", { rest_seconds: 120 }),
    ])]);
    assert.deepEqual(row.day?.exercises.map((e) => e.rest), ["1 min 30 s", null, null, "2 min"]);
  });

  it("lists the same exercise twice when it is planned twice", () => {
    const [row] = buildWeekSchedule([day(0, "Push", [planned("Bench", { position: 0 }), planned("Bench", { position: 1 })])]);
    assert.equal(row.day?.exercises.length, 2);
    assert.notEqual(row.day?.exercises[0].id, row.day?.exercises[1].id);
  });

  it("rejects a malformed weight or non-integer targets", () => {
    assert.throws(() => buildWeekSchedule([day(0, "x", [planned("A", { target_weight: "heavy" })])]));
    assert.throws(() => buildWeekSchedule([day(0, "x", [planned("A", { target_sets: 2.5 })])]), RangeError);
    assert.throws(() => buildWeekSchedule([day(0, "x", [planned("A", { target_reps: Number.NaN })])]), RangeError);
    assert.throws(() => buildWeekSchedule([day(0, "x", [planned("A", { rest_seconds: -5 })])]), RangeError);
  });

  it("does not change its input", () => {
    const input = [day(2, "B", [planned("Z", { position: 1 }), planned("Y", { position: 0 })]), day(0, "A")];
    const copy = JSON.parse(JSON.stringify(input));
    buildWeekSchedule(input);
    assert.deepEqual(input, copy);
  });
});
