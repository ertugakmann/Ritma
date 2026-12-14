import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatHeaderDate } from "./header-date.ts";

describe("formatHeaderDate", () => {
  const instant = new Date("2026-12-14T23:30:00Z"); // Monday in UTC, already Tuesday in Auckland

  it("uses the given timezone, not the machine's", () => {
    assert.deepEqual(formatHeaderDate("Pacific/Auckland", instant), { iso: "2026-12-15", long: "Tuesday 15 December", short: "Tue 15 Dec" });
    assert.deepEqual(formatHeaderDate("UTC", instant), { iso: "2026-12-14", long: "Monday 14 December", short: "Mon 14 Dec" });
  });

  it("goes backwards across the date line too", () => {
    assert.equal(formatHeaderDate("Pacific/Pago_Pago", instant)?.iso, "2026-12-14");
    assert.equal(formatHeaderDate("Pacific/Pago_Pago", new Date("2026-12-14T05:00:00Z"))?.iso, "2026-12-13");
  });

  it("handles a year boundary", () => {
    assert.equal(formatHeaderDate("Asia/Tokyo", new Date("2026-12-31T16:00:00Z"))?.iso, "2027-01-01");
  });

  it("returns null for an unknown timezone or an invalid date", () => {
    assert.equal(formatHeaderDate("Mars/Olympus", instant), null);
    assert.equal(formatHeaderDate("UTC", new Date(Number.NaN)), null);
  });
});
