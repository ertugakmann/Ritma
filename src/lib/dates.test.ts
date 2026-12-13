import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { addDays, dateRangeForDays, DEFAULT_RANGE, MAX_RANGE_DAYS, RANGE_PRESETS, localDateIn } from "./dates.ts";

const at = (iso: string) => new Date(iso);

describe("presets", () => {
  it("offers 90, 180 and 365 days, defaulting to 180, all within the API limit", () => {
    assert.deepEqual([...RANGE_PRESETS], [90, 180, 365]);
    assert.equal(DEFAULT_RANGE, 180);
    assert.ok(RANGE_PRESETS.every((d) => d <= MAX_RANGE_DAYS));
  });
});

describe("localDateIn", () => {
  it("gives today's date in the user's timezone, not UTC's", () => {
    const now = at("2026-12-13T23:30:00Z");
    assert.equal(localDateIn("UTC", now), "2026-12-13");
    assert.equal(localDateIn("Pacific/Auckland", now), "2026-12-14"); // already tomorrow there
    assert.equal(localDateIn("America/Los_Angeles", now), "2026-12-13");
    assert.equal(localDateIn("Asia/Kolkata", now), "2026-12-14"); // +05:30
  });

  it("changes date exactly at local midnight", () => {
    assert.equal(localDateIn("America/New_York", at("2026-12-13T04:59:59Z")), "2026-12-12");
    assert.equal(localDateIn("America/New_York", at("2026-12-13T05:00:00Z")), "2026-12-13");
  });

  it("follows daylight saving: spring forward (New York, 8 March 2026)", () => {
    assert.equal(localDateIn("America/New_York", at("2026-03-08T06:59:00Z")), "2026-03-08"); // 01:59 EST
    assert.equal(localDateIn("America/New_York", at("2026-03-08T07:00:00Z")), "2026-03-08"); // 03:00 EDT
    assert.equal(localDateIn("America/New_York", at("2026-03-09T03:59:00Z")), "2026-03-08"); // 23:59 EDT
    assert.equal(localDateIn("America/New_York", at("2026-03-09T04:00:00Z")), "2026-03-09"); // 00:00 EDT
  });

  it("follows daylight saving: fall back (New York, 1 November 2026)", () => {
    assert.equal(localDateIn("America/New_York", at("2026-11-01T03:59:00Z")), "2026-10-31"); // 23:59 EDT
    assert.equal(localDateIn("America/New_York", at("2026-11-01T04:00:00Z")), "2026-11-01"); // 00:00 EDT
    assert.equal(localDateIn("America/New_York", at("2026-11-02T04:59:00Z")), "2026-11-01"); // 23:59 EST
    assert.equal(localDateIn("America/New_York", at("2026-11-02T05:00:00Z")), "2026-11-02"); // 00:00 EST
  });

  it("follows daylight saving in Europe (London, 29 March and 25 October 2026)", () => {
    assert.equal(localDateIn("Europe/London", at("2026-03-28T23:59:00Z")), "2026-03-28");
    assert.equal(localDateIn("Europe/London", at("2026-03-29T00:00:00Z")), "2026-03-29");
    assert.equal(localDateIn("Europe/London", at("2026-03-29T22:59:00Z")), "2026-03-29"); // 23:59 BST
    assert.equal(localDateIn("Europe/London", at("2026-03-29T23:00:00Z")), "2026-03-30"); // 00:00 BST
    assert.equal(localDateIn("Europe/London", at("2026-10-25T22:59:00Z")), "2026-10-25"); // 23:59 BST
    assert.equal(localDateIn("Europe/London", at("2026-10-25T23:30:00Z")), "2026-10-25"); // 23:30 GMT
    assert.equal(localDateIn("Europe/London", at("2026-10-26T00:00:00Z")), "2026-10-26");
  });

  it("crosses the year boundary in the user's zone", () => {
    assert.equal(localDateIn("Pacific/Kiritimati", at("2026-12-31T10:30:00Z")), "2027-01-01"); // +14
    assert.equal(localDateIn("America/Los_Angeles", at("2027-01-01T07:30:00Z")), "2026-12-31");
  });

  it("rejects an unknown timezone and an invalid instant", () => {
    assert.throws(() => localDateIn("Not/AZone", at("2026-12-13T00:00:00Z")), RangeError);
    assert.throws(() => localDateIn("", at("2026-12-13T00:00:00Z")), RangeError);
    assert.throws(() => localDateIn("UTC", new Date("nope")), RangeError);
  });
});

describe("addDays", () => {
  it("moves across months, years and leap days", () => {
    assert.equal(addDays("2026-12-13", 1), "2026-12-14");
    assert.equal(addDays("2026-12-31", 1), "2027-01-01");
    assert.equal(addDays("2027-01-01", -1), "2026-12-31");
    assert.equal(addDays("2028-02-28", 1), "2028-02-29");
    assert.equal(addDays("2027-02-28", 1), "2027-03-01");
    assert.equal(addDays("2026-12-13", 0), "2026-12-13");
  });

  it("is not affected by daylight saving", () => {
    assert.equal(addDays("2026-03-07", 2), "2026-03-09");
    assert.equal(addDays("2026-10-31", 2), "2026-11-02");
  });

  it("rejects anything that is not a real date or whole number of days", () => {
    for (const bad of ["", "2026-13-01", "2026-02-30", "2026-2-3", "13/12/2026", "2026-12-13T00:00:00Z"]) {
      assert.throws(() => addDays(bad, 1), RangeError, bad);
    }
    assert.throws(() => addDays("2026-12-13", 1.5), RangeError);
    assert.throws(() => addDays("2026-12-13", Number.NaN), RangeError);
  });
});

describe("dateRangeForDays", () => {
  const now = at("2026-12-13T12:00:00Z");

  it("ends today and covers exactly that many days, both ends included", () => {
    for (const days of RANGE_PRESETS) {
      const { from, to } = dateRangeForDays(days, "UTC", now);
      assert.equal(to, "2026-12-13");
      const span = (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000 + 1;
      assert.equal(span, days);
    }
  });

  it("gives the known 90, 180 and 365 day starts", () => {
    assert.deepEqual(dateRangeForDays(90, "UTC", now), { from: "2026-09-15", to: "2026-12-13" });
    assert.deepEqual(dateRangeForDays(180, "UTC", now), { from: "2026-06-17", to: "2026-12-13" });
    assert.deepEqual(dateRangeForDays(365, "UTC", now), { from: "2025-12-14", to: "2026-12-13" });
  });

  it("uses the user's today, which can differ from UTC's", () => {
    assert.deepEqual(dateRangeForDays(90, "Pacific/Auckland", at("2026-12-13T23:30:00Z")), { from: "2026-09-16", to: "2026-12-14" });
  });

  it("crosses a year boundary", () => {
    const ny = at("2027-01-01T01:00:00Z"); // 31 Dec in Los Angeles, 1 Jan in UTC
    assert.deepEqual(dateRangeForDays(90, "America/Los_Angeles", ny), { from: "2026-10-03", to: "2026-12-31" });
    assert.deepEqual(dateRangeForDays(90, "Pacific/Kiritimati", at("2026-12-31T23:30:00Z")), { from: "2026-10-04", to: "2027-01-01" });
  });

  it("handles a leap year", () => {
    assert.deepEqual(dateRangeForDays(365, "UTC", at("2028-03-01T00:00:00Z")), { from: "2027-03-03", to: "2028-03-01" });
  });

  it("is not shifted by a daylight-saving change inside the range", () => {
    const { from, to } = dateRangeForDays(90, "America/New_York", at("2026-12-13T12:00:00Z")); // spans 1 Nov
    assert.equal(to, "2026-12-13");
    assert.equal(from, "2026-09-15");
  });

  it("accepts the API's maximum and refuses more", () => {
    assert.doesNotThrow(() => dateRangeForDays(MAX_RANGE_DAYS, "UTC", now));
    for (const bad of [0, -1, 367, 1.5, Number.NaN]) assert.throws(() => dateRangeForDays(bad, "UTC", now), RangeError, String(bad));
  });

  it("rejects a bad timezone or instant", () => {
    assert.throws(() => dateRangeForDays(90, "Mars/Base", now), RangeError);
    assert.throws(() => dateRangeForDays(90, "UTC", new Date("x")), RangeError);
  });
});
