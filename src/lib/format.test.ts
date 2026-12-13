import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { durationParts, formatWeightKg } from "./format.ts";

describe("durationParts", () => {
  it("has no value for null", () => {
    assert.deepEqual(durationParts(null), { value: "—" });
  });

  it("shows zero as 0 min", () => {
    assert.deepEqual(durationParts(0), { value: "0", unit: "min" });
  });

  it("rounds short durations to the nearest minute, half up", () => {
    assert.deepEqual(durationParts(1), { value: "0", unit: "min" });
    assert.deepEqual(durationParts(29), { value: "0", unit: "min" });
    assert.deepEqual(durationParts(30), { value: "1", unit: "min" });
    assert.deepEqual(durationParts(90), { value: "2", unit: "min" });
  });

  it("shows whole minutes under an hour", () => {
    assert.deepEqual(durationParts(45 * 60), { value: "45", unit: "min" });
    assert.deepEqual(durationParts(3569), { value: "59", unit: "min" });
  });

  it("switches to hours at 59.5 minutes, because minutes are rounded first", () => {
    assert.deepEqual(durationParts(3570), { value: "1", unit: "h" });
    assert.deepEqual(durationParts(3599), { value: "1", unit: "h" });
    assert.deepEqual(durationParts(3600), { value: "1", unit: "h" });
  });

  it("shows hours with at most one decimal", () => {
    assert.deepEqual(durationParts(5400), { value: "1.5", unit: "h" });
    assert.deepEqual(durationParts(7200), { value: "2", unit: "h" });
    assert.deepEqual(durationParts(9000), { value: "2.5", unit: "h" });
    assert.deepEqual(durationParts(4000), { value: "1.1", unit: "h" });
  });

  it("handles long totals", () => {
    assert.deepEqual(durationParts(86400), { value: "24", unit: "h" });
    assert.deepEqual(durationParts(360000), { value: "100", unit: "h" });
  });
});

describe("formatWeightKg", () => {
  it("drops trailing zeros from the API's two-decimal strings", () => {
    assert.equal(formatWeightKg("80.00"), "80 kg");
    assert.equal(formatWeightKg("62.50"), "62.5 kg");
    assert.equal(formatWeightKg("62.25"), "62.25 kg");
    assert.equal(formatWeightKg("0.00"), "0 kg");
  });

  it("accepts whole numbers and leading zeros", () => {
    assert.equal(formatWeightKg("100"), "100 kg");
    assert.equal(formatWeightKg("007.50"), "7.5 kg");
  });

  it("groups thousands like the other kg formats", () => {
    assert.equal(formatWeightKg("1250.00"), "1,250 kg");
    assert.equal(formatWeightKg("123456.78"), "123,456.78 kg");
  });

  it("never rounds the value", () => {
    assert.equal(formatWeightKg("0.125"), "0.125 kg");
    assert.equal(formatWeightKg("2.675"), "2.675 kg");
  });

  it("shows no value for null and undefined", () => {
    assert.equal(formatWeightKg(null), "—");
    assert.equal(formatWeightKg(undefined), "—");
  });

  it("shows no value, not 0 or NaN, for unusable input", () => {
    for (const bad of ["", " ", "abc", "NaN", "Infinity", "1e3", "1,5", ".5", "5.", "+5", "80 kg"]) {
      assert.equal(formatWeightKg(bad), "—", JSON.stringify(bad));
    }
    assert.equal(formatWeightKg(80 as unknown as string), "—");
  });
});
