import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { FrequencyBucket } from "../../types/analytics.ts";
import { formatPeriodLabel, frequencyChartPoints } from "./chart-data.ts";

const bucket = (period_start: string, sessions: number): FrequencyBucket => ({
  period_start,
  sessions,
  training_seconds: sessions * 3600,
});

/** 12 consecutive Mondays ending 2026-12-28, like the API's default response. */
const TWELVE_WEEKS = [
  "2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16",
  "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28",
].map((d, i) => bucket(d, i));

describe("formatPeriodLabel", () => {
  it("labels a week by its Monday, day first", () => {
    assert.equal(formatPeriodLabel("2026-12-28", "week"), "28 Dec");
    assert.equal(formatPeriodLabel("2026-12-07", "week"), "7 Dec");
  });

  it("crosses a month boundary", () => {
    assert.equal(formatPeriodLabel("2026-11-30", "week"), "30 Nov");
    assert.equal(formatPeriodLabel("2026-12-07", "week"), "7 Dec");
  });

  it("crosses a year boundary without showing a wrong month", () => {
    assert.equal(formatPeriodLabel("2026-12-28", "week"), "28 Dec");
    assert.equal(formatPeriodLabel("2027-01-04", "week"), "4 Jan");
  });

  it("is not shifted by daylight saving changes", () => {
    assert.equal(formatPeriodLabel("2026-03-30", "week"), "30 Mar");
    assert.equal(formatPeriodLabel("2026-10-26", "week"), "26 Oct");
  });

  it("labels months by name, adding the year only for January", () => {
    assert.equal(formatPeriodLabel("2026-11-01", "month"), "Nov");
    assert.equal(formatPeriodLabel("2026-12-01", "month"), "Dec");
    assert.equal(formatPeriodLabel("2027-01-01", "month"), "Jan 2027");
  });

  it("rejects values that are not YYYY-MM-DD dates", () => {
    for (const bad of ["", "soon", "2026-13-01", "2026-12-32", "28/12/2026", "2026-12-28T00:00:00Z"]) {
      assert.throws(() => formatPeriodLabel(bad, "week"), RangeError, JSON.stringify(bad));
    }
  });
});

describe("frequencyChartPoints", () => {
  it("keeps the newest 6 of 12 buckets, oldest first", () => {
    const points = frequencyChartPoints(TWELVE_WEEKS, "week", 6);
    assert.deepEqual(points.map((p) => p.key), [
      "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28",
    ]);
    assert.deepEqual(points.map((p) => p.value), [6, 7, 8, 9, 10, 11]);
  });

  it("marks only the last bucket as current", () => {
    const points = frequencyChartPoints(TWELVE_WEEKS, "week", 6);
    assert.deepEqual(points.map((p) => p.isCurrent), [false, false, false, false, false, true]);
  });

  it("labels across a month and a year boundary", () => {
    const weeks = ["2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11", "2027-01-18"]
      .map((d) => bucket(d, 1));
    assert.deepEqual(frequencyChartPoints(weeks, "week", 6).map((p) => p.label), [
      "14 Dec", "21 Dec", "28 Dec", "4 Jan", "11 Jan", "18 Jan",
    ]);
  });

  it("gives screen readers the year, so the axis label is not the only date", () => {
    const [december, january] = frequencyChartPoints([bucket("2026-12-28", 2), bucket("2027-01-04", 1)], "week", 6);
    assert.equal(december.description, "Week of 28 Dec 2026: 2 sessions");
    assert.equal(january.description, "Week of 4 Jan 2027: 1 session");
  });

  it("describes empty weeks as zero sessions", () => {
    const [point] = frequencyChartPoints([bucket("2026-12-07", 0)], "week", 6);
    assert.equal(point.value, 0);
    assert.equal(point.description, "Week of 7 Dec 2026: 0 sessions");
  });

  it("describes months", () => {
    const [point] = frequencyChartPoints([bucket("2027-01-01", 5)], "month", 6);
    assert.equal(point.label, "Jan 2027");
    assert.equal(point.description, "Jan 2027: 5 sessions");
  });

  it("keeps every bucket when there are fewer than asked for", () => {
    const points = frequencyChartPoints([bucket("2026-12-21", 3), bucket("2026-12-28", 4)], "week", 6);
    assert.equal(points.length, 2);
    assert.equal(points[1].isCurrent, true);
  });

  it("returns nothing for no buckets", () => {
    assert.deepEqual(frequencyChartPoints([], "week", 6), []);
  });

  it("does not change the buckets it was given", () => {
    const input = [...TWELVE_WEEKS];
    frequencyChartPoints(input, "week", 6);
    assert.deepEqual(input, TWELVE_WEEKS);
  });

  it("rejects a bad count and a malformed date instead of rendering nonsense", () => {
    assert.throws(() => frequencyChartPoints(TWELVE_WEEKS, "week", 0), RangeError);
    assert.throws(() => frequencyChartPoints(TWELVE_WEEKS, "week", 2.5), RangeError);
    assert.throws(() => frequencyChartPoints([bucket("not-a-date", 1)], "week", 6), RangeError);
  });
});
