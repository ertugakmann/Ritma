import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { localDateIn } from "../dates.ts";
import {
  DEFAULT_CHOICE,
  MAX_PERIODS,
  PERIOD_PRESETS,
  defaultChoiceFor,
  monthStart,
  periodRange,
  periodStart,
  periodsText,
  shiftMonths,
} from "./ranges.ts";

describe("presets", () => {
  it("offers the confirmed choices and defaults to 12 weeks", () => {
    assert.deepEqual(PERIOD_PRESETS.week, [12, 26, 52]);
    assert.deepEqual(PERIOD_PRESETS.month, [6, 12, 24]);
    assert.deepEqual(DEFAULT_CHOICE, { granularity: "week", periods: 12 });
    assert.deepEqual(defaultChoiceFor("month"), { granularity: "month", periods: 12 });
  });

  it("every preset is accepted by the backend limit", () => {
    for (const periods of [...PERIOD_PRESETS.week, ...PERIOD_PRESETS.month]) assert.ok(periods <= MAX_PERIODS);
  });
});

describe("monthStart / shiftMonths", () => {
  it("finds the first of the month and rejects fake dates", () => {
    assert.equal(monthStart("2026-12-15"), "2026-12-01");
    assert.equal(monthStart("2028-02-29"), "2028-02-01");
    assert.throws(() => monthStart("2026-02-30"), RangeError);
    assert.throws(() => monthStart("soon"), RangeError);
  });

  it("moves across year boundaries in both directions", () => {
    assert.equal(shiftMonths("2026-12-15", 0), "2026-12-01");
    assert.equal(shiftMonths("2026-12-15", -11), "2026-01-01");
    assert.equal(shiftMonths("2027-01-05", -1), "2026-12-01");
    assert.equal(shiftMonths("2027-01-05", -13), "2025-12-01");
    assert.equal(shiftMonths("2026-12-31", 1), "2027-01-01");
    assert.throws(() => shiftMonths("2026-12-15", 0.5), RangeError);
  });
});

describe("periodStart", () => {
  it("is the Monday for weeks and the first for months", () => {
    assert.equal(periodStart("week", "2026-12-20"), "2026-12-14"); // a Sunday
    assert.equal(periodStart("week", "2026-12-14"), "2026-12-14"); // a Monday
    assert.equal(periodStart("month", "2026-12-31"), "2026-12-01");
  });
});

describe("periodRange: weeks", () => {
  // 2026-12-15 is a Tuesday; its week starts on Monday 2026-12-14.
  it("starts N-1 Mondays before this week and ends today", () => {
    assert.deepEqual(periodRange({ granularity: "week", periods: 12 }, "2026-12-15"), { from: "2026-09-28", to: "2026-12-15" });
    assert.deepEqual(periodRange({ granularity: "week", periods: 26 }, "2026-12-15"), { from: "2026-06-22", to: "2026-12-15" });
    assert.deepEqual(periodRange({ granularity: "week", periods: 52 }, "2026-12-15"), { from: "2025-12-22", to: "2026-12-15" });
  });

  it("is the same week on a Monday and on a Sunday", () => {
    const monday = periodRange({ granularity: "week", periods: 12 }, "2026-12-14");
    const sunday = periodRange({ granularity: "week", periods: 12 }, "2026-12-20");
    assert.equal(monday.from, sunday.from);
    assert.equal(monday.from, "2026-09-28");
  });

  it("one period is just this week", () => {
    assert.deepEqual(periodRange({ granularity: "week", periods: 1 }, "2026-12-20"), { from: "2026-12-14", to: "2026-12-20" });
  });
});

describe("periodRange: months", () => {
  it("starts on the first of the month N-1 months back", () => {
    assert.deepEqual(periodRange({ granularity: "month", periods: 6 }, "2026-12-15"), { from: "2026-07-01", to: "2026-12-15" });
    assert.deepEqual(periodRange({ granularity: "month", periods: 12 }, "2026-12-15"), { from: "2026-01-01", to: "2026-12-15" });
    assert.deepEqual(periodRange({ granularity: "month", periods: 24 }, "2026-12-15"), { from: "2025-01-01", to: "2026-12-15" });
  });

  it("crosses New Year", () => {
    assert.deepEqual(periodRange({ granularity: "month", periods: 12 }, "2027-01-05"), { from: "2026-02-01", to: "2027-01-05" });
  });

  it("handles the end of a short month", () => {
    assert.deepEqual(periodRange({ granularity: "month", periods: 2 }, "2028-03-31"), { from: "2028-02-01", to: "2028-03-31" });
  });
});

describe("periodRange: timezone", () => {
  // Sunday 2026-12-20 23:30 UTC: still Sunday in Los Angeles, already Monday 21st in Auckland.
  const instant = new Date("2026-12-20T23:30:00Z");

  it("uses the date in the user's timezone, so the week can differ from UTC's", () => {
    const la = localDateIn("America/Los_Angeles", instant);
    const auckland = localDateIn("Pacific/Auckland", instant);
    assert.equal(la, "2026-12-20");
    assert.equal(auckland, "2026-12-21");
    const choice = { granularity: "week", periods: 12 } as const;
    assert.deepEqual(periodRange(choice, la), { from: "2026-09-28", to: "2026-12-20" });
    assert.deepEqual(periodRange(choice, auckland), { from: "2026-10-05", to: "2026-12-21" });
  });
});

describe("periodRange: validation", () => {
  it("rejects counts the backend would refuse", () => {
    for (const periods of [0, -1, 1.5, MAX_PERIODS + 1, Number.NaN]) {
      assert.throws(() => periodRange({ granularity: "week", periods }, "2026-12-15"), RangeError);
    }
    assert.doesNotThrow(() => periodRange({ granularity: "month", periods: MAX_PERIODS }, "2026-12-15"));
  });

  it("rejects an unknown granularity and a bad date", () => {
    assert.throws(() => periodRange({ granularity: "year" as "week", periods: 12 }, "2026-12-15"), RangeError);
    assert.throws(() => periodRange({ granularity: "week", periods: 12 }, "2026-13-01"), RangeError);
  });
});

describe("periodsText", () => {
  it("pluralises", () => {
    assert.equal(periodsText("week", 12), "12 weeks");
    assert.equal(periodsText("month", 1), "1 month");
  });
});
