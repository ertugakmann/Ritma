import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { InvalidDecimalError, parseDecimal, parseNullableDecimal } from "./decimal.ts";

describe("parseDecimal", () => {
  it("parses the API's two-decimal strings", () => {
    assert.equal(parseDecimal("80.00"), 80);
    assert.equal(parseDecimal("0.00"), 0);
    assert.equal(parseDecimal("102.50"), 102.5);
    assert.equal(parseDecimal("1234567.89"), 1234567.89);
  });

  it("accepts whole numbers and a sign", () => {
    assert.equal(parseDecimal("7"), 7);
    assert.equal(parseDecimal("-2.50"), -2.5);
  });

  it("never returns negative zero", () => {
    assert.ok(Object.is(parseDecimal("-0.00"), 0));
  });

  it("rejects malformed strings instead of returning 0 or NaN", () => {
    for (const bad of ["", " ", "abc", "NaN", "Infinity", "1e3", "1,5", "1.", ".5", "+5", " 5", "5 ", "0x10", "1.2.3", "--1"]) {
      assert.throws(() => parseDecimal(bad), InvalidDecimalError, JSON.stringify(bad));
    }
  });

  it("rejects values that are not strings", () => {
    for (const bad of [80, null, undefined, {}, [], true]) {
      assert.throws(() => parseDecimal(bad), InvalidDecimalError);
    }
  });

  it("rejects numbers too large to be represented exactly", () => {
    assert.throws(() => parseDecimal("9007199254740993"), InvalidDecimalError);
    assert.throws(() => parseDecimal("9".repeat(400)), InvalidDecimalError);
  });

  it("names the offending value in the error", () => {
    assert.throws(() => parseDecimal("x"), /"x"/);
  });
});

describe("parseNullableDecimal", () => {
  it("keeps null as null", () => {
    assert.equal(parseNullableDecimal(null), null);
  });

  it("parses valid strings", () => {
    assert.equal(parseNullableDecimal("60.00"), 60);
    assert.equal(parseNullableDecimal("0.00"), 0);
  });

  it("rejects undefined and invalid strings", () => {
    assert.throws(() => parseNullableDecimal(undefined), InvalidDecimalError);
    assert.throws(() => parseNullableDecimal("oops"), InvalidDecimalError);
  });
});
