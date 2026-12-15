import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { advanceNow } from "./use-now.ts";

describe("advanceNow", () => {
  const evening = new Date("2026-12-14T23:30:00Z"); // Mon 14 Dec in UTC, already Tue 15 Dec in Auckland

  it("keeps the same Date (so nothing re-renders) while the user's date is unchanged", () => {
    const later = new Date("2026-12-14T23:45:00Z");
    assert.equal(advanceNow(evening, later, "UTC"), evening);
    assert.equal(advanceNow(evening, later, "Pacific/Auckland"), evening);
  });

  it("moves on at the user's midnight, which differs by timezone", () => {
    const afterUtcMidnight = new Date("2026-12-15T00:05:00Z");
    assert.equal(advanceNow(evening, afterUtcMidnight, "UTC"), afterUtcMidnight); // new day in UTC
    assert.equal(advanceNow(evening, afterUtcMidnight, "Pacific/Auckland"), evening); // still the same Auckland day
    const aucklandMidnight = new Date("2026-12-15T11:00:00Z"); // Wed 16 Dec 00:00 in Auckland (UTC+13)
    assert.equal(advanceNow(evening, aucklandMidnight, "Pacific/Auckland"), aucklandMidnight);
  });

  it("catches up in one step after a page was hidden for several days", () => {
    const returned = new Date("2026-12-19T08:00:00Z");
    assert.equal(advanceNow(evening, returned, "UTC"), returned);
    assert.equal(advanceNow(evening, returned, "Pacific/Auckland"), returned);
  });

  it("handles a year boundary", () => {
    const before = new Date("2026-12-31T23:30:00Z");
    const after = new Date("2027-01-01T00:30:00Z");
    assert.equal(advanceNow(before, after, "UTC"), after);
  });

  it("leaves the clock alone when the timezone is missing or unknown", () => {
    const much = new Date("2027-06-01T00:00:00Z");
    assert.equal(advanceNow(evening, much, null), evening);
    assert.equal(advanceNow(evening, much, "Mars/Olympus"), evening);
  });
});
