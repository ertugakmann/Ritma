import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { WEEKDAY_NAMES, WEEKDAY_SHORT_NAMES, currentWeek, weekDates, weekStart, weekdayIndex } from "./week.ts";

const at = (iso: string) => new Date(iso);

describe("names", () => {
  it("run Monday to Sunday, matching the backend's 0-6", () => {
    assert.equal(WEEKDAY_NAMES.length, 7);
    assert.equal(WEEKDAY_NAMES[0], "Monday");
    assert.equal(WEEKDAY_NAMES[6], "Sunday");
    assert.deepEqual(WEEKDAY_SHORT_NAMES.map((n, i) => WEEKDAY_NAMES[i].startsWith(n)), Array(7).fill(true));
  });
});

describe("weekdayIndex", () => {
  it("numbers every weekday of 7-13 December 2026, Monday = 0", () => {
    const week = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13"];
    assert.deepEqual(week.map(weekdayIndex), [0, 1, 2, 3, 4, 5, 6]);
  });

  it("handles month, year and leap-day boundaries", () => {
    assert.equal(weekdayIndex("2026-03-01"), 6); // Sunday
    assert.equal(weekdayIndex("2026-12-31"), 3); // Thursday
    assert.equal(weekdayIndex("2027-01-01"), 4); // Friday
    assert.equal(weekdayIndex("2024-02-29"), 3); // Thursday
    assert.equal(weekdayIndex("2028-02-29"), 1); // Tuesday
    assert.equal(weekdayIndex("2028-12-31"), 6); // Sunday
  });

  it("rejects anything that is not a real date", () => {
    for (const bad of ["", "2026-02-30", "2026-13-01", "13/12/2026", "2026-12-13T00:00:00Z", "soon"]) {
      assert.throws(() => weekdayIndex(bad), RangeError, bad);
    }
  });
});

describe("weekStart", () => {
  it("is the same Monday for every day of one week", () => {
    for (const d of ["2026-12-07", "2026-12-08", "2026-12-10", "2026-12-13"]) assert.equal(weekStart(d), "2026-12-07");
  });

  it("starts a new week on Monday, not Sunday", () => {
    assert.equal(weekStart("2026-12-13"), "2026-12-07"); // Sunday belongs to the week before
    assert.equal(weekStart("2026-12-14"), "2026-12-14");
  });

  it("goes back across a month boundary", () => {
    assert.equal(weekStart("2026-03-01"), "2026-02-23"); // Sunday
    assert.equal(weekStart("2026-11-01"), "2026-10-26");
  });

  it("goes back across a year boundary", () => {
    assert.equal(weekStart("2027-01-01"), "2026-12-28");
    assert.equal(weekStart("2027-01-03"), "2026-12-28");
  });

  it("goes back across a leap day", () => {
    assert.equal(weekStart("2028-03-05"), "2028-02-28");
    assert.equal(weekStart("2028-02-29"), "2028-02-28");
  });
});

describe("weekDates", () => {
  it("lists Monday to Sunday", () => {
    assert.deepEqual(weekDates("2026-12-09"), ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13"]);
  });

  it("spans two years", () => {
    assert.deepEqual(weekDates("2027-01-01"), ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"]);
  });

  it("includes a leap day", () => {
    assert.deepEqual(weekDates("2028-02-29"), ["2028-02-28", "2028-02-29", "2028-03-01", "2028-03-02", "2028-03-03", "2028-03-04", "2028-03-05"]);
  });

  it("spans a month boundary", () => {
    assert.deepEqual(weekDates("2026-03-01").slice(0, 2), ["2026-02-23", "2026-02-24"]);
    assert.equal(weekDates("2026-03-01")[6], "2026-03-01");
  });

  it("is always seven consecutive days, Monday first", () => {
    for (const d of ["2026-01-01", "2026-06-15", "2026-12-31", "2028-02-29", "2024-12-30"]) {
      const dates = weekDates(d);
      assert.equal(dates.length, 7);
      assert.equal(weekdayIndex(dates[0]), 0);
      assert.equal(weekdayIndex(dates[6]), 6);
      assert.ok(dates.includes(d));
    }
  });
});

describe("currentWeek", () => {
  it("uses the user's today, so the week turns over at their midnight", () => {
    const now = at("2026-12-13T23:30:00Z"); // Sunday in UTC and Los Angeles
    const la = currentWeek("America/Los_Angeles", now);
    assert.deepEqual([la.today, la.weekday, la.start], ["2026-12-13", 6, "2026-12-07"]);
    const auckland = currentWeek("Pacific/Auckland", now); // already Monday there
    assert.deepEqual([auckland.today, auckland.weekday, auckland.start], ["2026-12-14", 0, "2026-12-14"]);
    assert.equal(auckland.dates[0], "2026-12-14");
    assert.equal(auckland.dates[6], "2026-12-20");
  });

  it("does not depend on the machine's timezone", () => {
    const original = process.env.TZ;
    try {
      const results = ["UTC", "Pacific/Kiritimati", "America/Los_Angeles"].map((tz) => {
        process.env.TZ = tz;
        return currentWeek("Europe/London", at("2026-12-13T12:00:00Z")).today;
      });
      assert.deepEqual(results, ["2026-12-13", "2026-12-13", "2026-12-13"]);
    } finally {
      if (original === undefined) delete process.env.TZ;
      else process.env.TZ = original;
    }
  });

  it("is correct on the day clocks go forward (New York, Sunday 8 March 2026)", () => {
    const before = currentWeek("America/New_York", at("2026-03-08T06:59:00Z")); // 01:59 EST
    const after = currentWeek("America/New_York", at("2026-03-08T07:00:00Z")); // 03:00 EDT
    for (const w of [before, after]) assert.deepEqual([w.today, w.weekday, w.start], ["2026-03-08", 6, "2026-03-02"]);
    assert.equal(currentWeek("America/New_York", at("2026-03-09T04:00:00Z")).start, "2026-03-09"); // Monday 00:00 EDT
  });

  it("is correct on the day clocks go back (New York, Sunday 1 November 2026)", () => {
    for (const instant of ["2026-11-01T04:00:00Z", "2026-11-01T05:30:00Z", "2026-11-02T04:59:00Z"]) {
      const w = currentWeek("America/New_York", at(instant));
      assert.deepEqual([w.today, w.weekday, w.start], ["2026-11-01", 6, "2026-10-26"], instant);
    }
    assert.equal(currentWeek("America/New_York", at("2026-11-02T05:00:00Z")).start, "2026-11-02"); // Monday 00:00 EST
  });

  it("is correct around the European changes (London, 29 March and 25 October 2026)", () => {
    assert.deepEqual(
      [currentWeek("Europe/London", at("2026-03-29T00:30:00Z")).start, currentWeek("Europe/London", at("2026-03-29T22:59:00Z")).start],
      ["2026-03-23", "2026-03-23"],
    );
    assert.equal(currentWeek("Europe/London", at("2026-03-29T23:00:00Z")).start, "2026-03-30"); // Monday 00:00 BST
    assert.equal(currentWeek("Europe/London", at("2026-10-25T23:30:00Z")).start, "2026-10-19"); // still Sunday, 23:30 GMT
    assert.equal(currentWeek("Europe/London", at("2026-10-26T00:00:00Z")).start, "2026-10-26");
  });

  it("covers a week that crosses the new year", () => {
    const w = currentWeek("America/Los_Angeles", at("2027-01-01T20:00:00Z")); // Friday 1 Jan, noon in LA
    assert.deepEqual([w.today, w.weekday, w.start], ["2027-01-01", 4, "2026-12-28"]);
    assert.deepEqual([w.dates[0], w.dates[3], w.dates[4], w.dates[6]], ["2026-12-28", "2026-12-31", "2027-01-01", "2027-01-03"]);
  });

  it("uses the user's date near New Year in far-east and far-west zones", () => {
    const instant = at("2026-12-31T23:30:00Z");
    assert.equal(currentWeek("Pacific/Kiritimati", instant).today, "2027-01-01"); // +14
    assert.equal(currentWeek("Pacific/Pago_Pago", instant).today, "2026-12-31"); // -11
  });

  it("handles a leap year", () => {
    const w = currentWeek("UTC", at("2028-02-29T10:00:00Z"));
    assert.deepEqual([w.today, w.weekday, w.start], ["2028-02-29", 1, "2028-02-28"]);
    assert.equal(w.dates[6], "2028-03-05");
  });

  it("always returns Monday to Sunday containing today", () => {
    const w = currentWeek("Asia/Kolkata", at("2026-12-13T20:00:00Z")); // 01:30 Monday 14 Dec in India
    assert.equal(w.today, "2026-12-14");
    assert.equal(w.dates.length, 7);
    assert.equal(w.dates[w.weekday], w.today);
  });

  it("rejects a bad timezone or instant", () => {
    assert.throws(() => currentWeek("Mars/Base", at("2026-12-13T00:00:00Z")), RangeError);
    assert.throws(() => currentWeek("UTC", new Date("nope")), RangeError);
  });
});
