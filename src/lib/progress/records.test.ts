import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { PersonalRecordItem } from "../../types/analytics.ts";
import { exerciseOptions, mapPersonalRecords } from "./records.ts";

const item = (over: Partial<PersonalRecordItem> = {}): PersonalRecordItem => ({
  exercise_id: 1,
  exercise_name: "Bench Press",
  heaviest_weight: null,
  best_reps_at_weight: null,
  bodyweight_best_reps: null,
  estimated_1rm: null,
  ...over,
});

const FULL = item({
  heaviest_weight: { weight: "102.50", reps: 3, date: "2026-12-07" },
  best_reps_at_weight: { weight: "60.00", reps: 12, date: "2026-11-30" },
  bodyweight_best_reps: { reps: 20, date: "2026-10-26" },
  estimated_1rm: { value: "112.75", source_weight: "102.50", source_reps: 3, date: "2026-12-07", estimated: true },
});

describe("mapPersonalRecords: all four records", () => {
  const [card] = mapPersonalRecords([FULL]);

  it("keeps a fixed, readable order", () => {
    assert.deepEqual(card.metrics.map((m) => m.kind), ["heaviest", "oneRepMax", "mostReps", "unweightedReps"]);
  });

  it("formats heaviest weight with reps and a dated, year-bearing detail", () => {
    assert.deepEqual(card.metrics[0], {
      kind: "heaviest", label: "Heaviest weight", value: "102.5 kg", detail: "3 reps · 7 Dec 2026", estimate: false,
    });
  });

  it("labels the most-reps record as one weighted set and names the weight used", () => {
    assert.deepEqual(card.metrics[2], {
      kind: "mostReps", label: "Most reps in a weighted set", value: "12 reps", detail: "With 60 kg · 30 Nov 2026", estimate: false,
    });
  });

  it("does not claim the unweighted record is bodyweight", () => {
    const m = card.metrics[3];
    assert.equal(m.label, "Most reps, no weight recorded");
    assert.doesNotMatch(`${m.label} ${m.value} ${m.detail}`, /body/i);
    assert.deepEqual([m.value, m.detail], ["20 reps", "26 Oct 2026"]);
  });

  it("uses the backend's 1RM value, marks it as an estimate and shows its source set", () => {
    assert.deepEqual(card.metrics[1], {
      kind: "oneRepMax", label: "Estimated 1RM", value: "112.75 kg", detail: "From 102.5 kg × 3 · 7 Dec 2026", estimate: true,
    });
  });
});

describe("mapPersonalRecords: the estimated flag", () => {
  it("shows a single-rep 1RM as the lift itself, not an estimate", () => {
    const [card] = mapPersonalRecords([
      item({ estimated_1rm: { value: "140.00", source_weight: "140.00", source_reps: 1, date: "2026-12-01", estimated: false } }),
    ]);
    assert.deepEqual(card.metrics[0], {
      kind: "oneRepMax", label: "1RM", value: "140 kg", detail: "Lifted for 1 rep · 1 Dec 2026", estimate: false,
    });
  });
});

describe("mapPersonalRecords: nullable records", () => {
  const cases: [string, Partial<PersonalRecordItem>, string[]][] = [
    ["only heaviest", { heaviest_weight: FULL.heaviest_weight }, ["heaviest"]],
    ["only most reps", { best_reps_at_weight: FULL.best_reps_at_weight }, ["mostReps"]],
    ["only unweighted reps", { bodyweight_best_reps: FULL.bodyweight_best_reps }, ["unweightedReps"]],
    ["only 1RM", { estimated_1rm: FULL.estimated_1rm }, ["oneRepMax"]],
    ["weighted without a 1RM (more than 12 reps)", { heaviest_weight: FULL.heaviest_weight, best_reps_at_weight: FULL.best_reps_at_weight }, ["heaviest", "mostReps"]],
    ["weighted and unweighted, no 1RM", { heaviest_weight: FULL.heaviest_weight, bodyweight_best_reps: FULL.bodyweight_best_reps }, ["heaviest", "unweightedReps"]],
  ];
  for (const [name, fields, kinds] of cases) {
    it(`${name} shows exactly those records`, () => {
      const result = mapPersonalRecords([item(fields)]);
      assert.deepEqual(result[0].metrics.map((m) => m.kind), kinds);
    });
  }

  it("drops an exercise with no record at all instead of rendering an empty card", () => {
    assert.deepEqual(mapPersonalRecords([item()]), []);
  });

  it("never turns a missing record into a zero", () => {
    const text = JSON.stringify(mapPersonalRecords([item({ heaviest_weight: FULL.heaviest_weight })]));
    assert.doesNotMatch(text, /"value":"0/);
  });
});

describe("mapPersonalRecords: exercises", () => {
  it("returns nothing for an empty response", () => {
    assert.deepEqual(mapPersonalRecords([]), []);
  });

  it("keeps the API's order (latest activity first)", () => {
    const names = ["Squat", "Deadlift", "Bench Press"];
    const result = mapPersonalRecords(names.map((n, i) => item({ exercise_id: i + 1, exercise_name: n, heaviest_weight: FULL.heaviest_weight })));
    assert.deepEqual(result.map((r) => r.name), names);
  });

  it("shows history of a deleted exercise (null id) and flags it", () => {
    const [card] = mapPersonalRecords([item({ exercise_id: null, exercise_name: "Old Lift", heaviest_weight: FULL.heaviest_weight })]);
    assert.equal(card.removed, true);
    assert.equal(card.name, "Old Lift");
    assert.equal(card.key, "removed:old lift");
  });

  it("flags live exercises as not removed and keys them by id", () => {
    const [card] = mapPersonalRecords([item({ exercise_id: 7, heaviest_weight: FULL.heaviest_weight })]);
    assert.equal(card.removed, false);
    assert.equal(card.key, "exercise:7");
  });

  it("gives every card a unique key, even for a deleted and a live exercise of the same name", () => {
    const result = mapPersonalRecords([
      item({ exercise_id: 3, exercise_name: "Row", heaviest_weight: FULL.heaviest_weight }),
      item({ exercise_id: null, exercise_name: "Row", heaviest_weight: FULL.heaviest_weight }),
    ]);
    assert.equal(new Set(result.map((r) => r.key)).size, 2);
  });
});

describe("mapPersonalRecords: formatting", () => {
  it("formats decimal weights exactly", () => {
    const [card] = mapPersonalRecords([item({ heaviest_weight: { weight: "62.50", reps: 5, date: "2026-12-07" } })]);
    assert.equal(card.metrics[0].value, "62.5 kg");
    const [whole] = mapPersonalRecords([item({ heaviest_weight: { weight: "80.00", reps: 5, date: "2026-12-07" } })]);
    assert.equal(whole.metrics[0].value, "80 kg");
  });

  it("uses singular for one rep", () => {
    const [card] = mapPersonalRecords([item({ heaviest_weight: { weight: "100.00", reps: 1, date: "2026-12-07" } })]);
    assert.equal(card.metrics[0].detail, "1 rep · 7 Dec 2026");
  });

  it("shows the year, across a year boundary", () => {
    const [card] = mapPersonalRecords([item({ heaviest_weight: { weight: "50.00", reps: 5, date: "2027-01-02" } })]);
    assert.equal(card.metrics[0].detail, "5 reps · 2 Jan 2027");
  });

  it("rejects a malformed weight or date instead of showing nonsense", () => {
    assert.throws(() => mapPersonalRecords([item({ heaviest_weight: { weight: "heavy", reps: 5, date: "2026-12-07" } })]));
    assert.throws(() => mapPersonalRecords([item({ heaviest_weight: { weight: "50.00", reps: 5, date: "garbage" } })]));
    assert.throws(() => mapPersonalRecords([item({ bodyweight_best_reps: { reps: 5, date: "2026-13-40" } })]));
    assert.throws(() => mapPersonalRecords([item({ estimated_1rm: { value: "x", source_weight: "50.00", source_reps: 3, date: "2026-12-07", estimated: true } })]));
  });

  it("does not change its input", () => {
    const input = [FULL];
    const copy = JSON.parse(JSON.stringify(input));
    mapPersonalRecords(input);
    assert.deepEqual(input, copy);
  });
});

describe("exerciseOptions", () => {
  const records = (items: PersonalRecordItem[]) => mapPersonalRecords(items.map((i) => ({ ...i, heaviest_weight: FULL.heaviest_weight })));

  it("lists live exercises only, in the records' order", () => {
    const options = exerciseOptions(records([
      item({ exercise_id: 5, exercise_name: "Squat" }),
      item({ exercise_id: null, exercise_name: "Old Lift" }),
      item({ exercise_id: 2, exercise_name: "Bench Press" }),
    ]));
    assert.deepEqual(options, [{ id: 5, label: "Squat" }, { id: 2, label: "Bench Press" }]);
  });

  it("keeps deleted exercises out of the picker but in the records", () => {
    const mapped = records([item({ exercise_id: null, exercise_name: "Old Lift" })]);
    assert.equal(mapped.length, 1);
    assert.deepEqual(exerciseOptions(mapped), []);
  });

  it("is empty when there are no records", () => {
    assert.deepEqual(exerciseOptions([]), []);
  });

  it("tells same-named exercises apart by id, leaving unique names plain", () => {
    const options = exerciseOptions(records([
      item({ exercise_id: 3, exercise_name: "Row" }),
      item({ exercise_id: 9, exercise_name: "row" }),
      item({ exercise_id: 4, exercise_name: "Squat" }),
    ]));
    assert.deepEqual(options, [{ id: 3, label: "Row (#3)" }, { id: 9, label: "row (#9)" }, { id: 4, label: "Squat" }]);
    assert.equal(new Set(options.map((o) => o.label)).size, 3);
    assert.deepEqual(options.map((o) => o.id), [3, 9, 4]);
  });

  it("carries the exercise id on each record", () => {
    assert.deepEqual(records([item({ exercise_id: 7 }), item({ exercise_id: null })]).map((r) => r.exerciseId), [7, null]);
  });
});
