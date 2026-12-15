import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { compare, roundTo, summarizeSeries } from "./summary.ts";

const weeks = (...values: number[]) =>
  values.map((value, i) => ({ start: ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"][i + 4 - values.length], value }));

describe("compare", () => {
  it("gives a whole percent of the previous value", () => {
    assert.deepEqual(compare(6, 4), { latest: 6, previous: 4, change: 2, percent: 50 });
    assert.deepEqual(compare(1, 3), { latest: 1, previous: 3, change: -2, percent: -67 });
    assert.equal(compare(4, 4).percent, 0);
  });

  it("never divides by zero", () => {
    assert.deepEqual(compare(3, 0), { latest: 3, previous: 0, change: 3, percent: null });
    assert.deepEqual(compare(0, 0), { latest: 0, previous: 0, change: 0, percent: null });
  });
});

describe("roundTo", () => {
  it("rounds half up without float noise", () => {
    assert.equal(roundTo(1.005, 2), 1.01);
    assert.equal(roundTo(2.25, 1), 2.3);
    assert.equal(roundTo(2.5, 0), 3);
  });
});

describe("summarizeSeries: weeks", () => {
  // Wednesday 2026-12-16: the week of 2026-12-14 is still running.
  const today = "2026-12-16";

  it("keeps the unfinished current week out of the average and the comparison", () => {
    const s = summarizeSeries(weeks(2, 4, 1), "week", today);
    assert.equal(s.total, 7);
    assert.deepEqual(s.current, { start: "2026-12-14", value: 1 });
    assert.equal(s.completeCount, 2);
    assert.equal(s.average, 3);
    assert.deepEqual(s.comparison, { latest: 4, previous: 2, change: 2, percent: 100 });
  });

  it("finds the best period, the most recent of equal ones", () => {
    assert.deepEqual(summarizeSeries(weeks(4, 1, 4), "week", today).best, { start: "2026-12-14", value: 4 });
    assert.deepEqual(summarizeSeries(weeks(5, 4, 1), "week", today).best, { start: "2026-11-30", value: 5 });
  });

  it("has no best when it would mean nothing", () => {
    assert.equal(summarizeSeries(weeks(0, 0, 0), "week", today).best, null);
    assert.equal(summarizeSeries(weeks(0, 3, 0), "week", today).best, null); // only one active period
  });

  it("has no comparison with fewer than two complete periods, and no average with none", () => {
    const one = summarizeSeries(weeks(3, 1), "week", today);
    assert.equal(one.comparison, null);
    assert.equal(one.average, 3);
    const none = summarizeSeries(weeks(2), "week", today);
    assert.equal(none.comparison, null);
    assert.equal(none.average, null);
    assert.equal(none.completeCount, 0);
  });

  it("gives no percentage when the previous period is zero", () => {
    const s = summarizeSeries(weeks(0, 3, 1), "week", today);
    assert.equal(s.comparison?.percent, null);
    assert.equal(s.comparison?.change, 3);
  });

  it("is all zeros for an empty history", () => {
    const s = summarizeSeries(weeks(0, 0, 0), "week", today);
    assert.equal(s.total, 0);
    assert.equal(s.average, 0);
    assert.equal(s.comparison?.percent, null);
  });

  it("treats every period as complete when the series stops before this week", () => {
    const s = summarizeSeries(weeks(2, 4, 1).slice(0, 2), "week", today); // ends 2026-12-07
    assert.equal(s.current, null);
    assert.equal(s.completeCount, 2);
  });

  it("an empty series is safe", () => {
    const s = summarizeSeries([], "week", today);
    assert.deepEqual([s.total, s.average, s.best, s.comparison, s.current], [0, null, null, null, null]);
  });

  it("rounds the average to the requested decimals", () => {
    assert.equal(summarizeSeries(weeks(1, 2, 2, 9).slice(0, 3), "week", "2026-12-22").average, 1.7);
    assert.equal(summarizeSeries(weeks(1, 2, 2).map((p) => ({ ...p, value: p.value * 10 })), "week", "2026-12-22", 0).average, 17);
  });
});

describe("summarizeSeries: months", () => {
  const months = [
    { start: "2026-10-01", value: 10 },
    { start: "2026-11-01", value: 12 },
    { start: "2026-12-01", value: 3 },
  ];

  it("uses the month containing today as the incomplete one", () => {
    const s = summarizeSeries(months, "month", "2026-12-15");
    assert.deepEqual(s.current, { start: "2026-12-01", value: 3 });
    assert.equal(s.average, 11);
    assert.deepEqual(s.comparison, { latest: 12, previous: 10, change: 2, percent: 20 });
  });

  it("on the last day of the month the current month is still the incomplete one", () => {
    assert.equal(summarizeSeries(months, "month", "2026-12-31").current?.value, 3);
  });
});
