import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatDuration,
  formatDurationShort,
  formatSessions,
  formatSessionsShort,
  formatVolume,
  formatVolumeShort,
} from "./format.ts";

describe("formatSessions", () => {
  it("pluralises and keeps one decimal for averages", () => {
    assert.equal(formatSessions(0), "0 sessions");
    assert.equal(formatSessions(1), "1 session");
    assert.equal(formatSessions(2.4), "2.4 sessions");
    assert.equal(formatSessions(34), "34 sessions");
    assert.equal(formatSessionsShort(2.5), "2.5");
  });
});

describe("formatVolume", () => {
  it("separates thousands and keeps the API's two decimals without padding", () => {
    assert.equal(formatVolume(0), "0 kg");
    assert.equal(formatVolume(12500), "12,500 kg");
    assert.equal(formatVolume(1234567.5), "1,234,567.5 kg");
    assert.equal(formatVolume(80.25), "80.25 kg");
  });

  it("has a compact form for bar labels", () => {
    assert.equal(formatVolumeShort(850), "850");
    assert.equal(formatVolumeShort(12500), "12.5k");
    assert.equal(formatVolumeShort(1_200_000), "1.2M");
    assert.equal(formatVolumeShort(0), "0");
    assert.equal(formatVolumeShort(999.96), "1,000");
    assert.equal(formatVolumeShort(999_960), "1M");
    assert.equal(formatVolumeShort(1000), "1k");
  });
});

describe("formatDuration", () => {
  it("is whole minutes, then hours and minutes", () => {
    assert.equal(formatDuration(0), "0 min");
    assert.equal(formatDuration(20), "<1 min");
    assert.equal(formatDuration(45 * 60), "45 min");
    assert.equal(formatDuration(3600), "1 h");
    assert.equal(formatDuration(5400), "1 h 30 min");
    assert.equal(formatDuration(52 * 3600 + 10 * 60), "52 h 10 min");
  });

  it("rounds to the nearest minute, so 59.5 minutes reads as 1 h", () => {
    assert.equal(formatDuration(59 * 60 + 40), "1 h");
  });

  it("has a compact form for bar labels", () => {
    assert.equal(formatDurationShort(0), "0");
    assert.equal(formatDurationShort(45 * 60), "45m");
    assert.equal(formatDurationShort(5400), "1.5h");
    assert.equal(formatDurationShort(10 * 3600), "10h");
  });
});
