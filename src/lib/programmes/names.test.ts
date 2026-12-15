import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseName } from "./names.ts";

describe("parseName", () => {
  it("accepts a normal name unchanged", () => {
    assert.deepEqual(parseName("Push Pull Legs"), { ok: true, value: "Push Pull Legs" });
  });

  it("trims and collapses whitespace like the backend, including tabs and newlines", () => {
    assert.deepEqual(parseName("  Upper \t  Lower\n split  "), { ok: true, value: "Upper Lower split" });
  });

  it("normalises to NFC so a decomposed accent matches the stored form", () => {
    const decomposed = "Café";
    assert.deepEqual(parseName(decomposed), { ok: true, value: "Café" });
  });

  it("refuses an empty or blank name", () => {
    for (const text of ["", "   ", "\t\n"]) {
      const result = parseName(text, "programme name");
      assert.equal(result.ok, false, JSON.stringify(text));
      if (!result.ok) assert.equal(result.message, "Enter a programme name.");
    }
  });

  it("allows exactly 100 characters and refuses 101", () => {
    assert.equal(parseName("a".repeat(100)).ok, true);
    const result = parseName("a".repeat(101));
    assert.equal(result.ok, false);
    if (!result.ok) assert.match(result.message, /at most 100/);
  });

  it("counts characters like the backend (code points): 100 emoji fit", () => {
    assert.equal(parseName("💪".repeat(100)).ok, true);
    assert.equal(parseName("💪".repeat(101)).ok, false);
  });

  it("measures the length after cleaning, not before", () => {
    assert.equal(parseName(`${"a".repeat(100)}${" ".repeat(50)}`).ok, true);
    assert.equal(parseName("a".repeat(250) + " ".repeat(250) + "b").ok, false); // over the 500-character raw cap
  });

  it("refuses control, invisible and text-direction characters", () => {
    for (const text of ["a\u0000b", "a​b", "a﻿b", "a‮b", "a⁦b", "a\u0007b"]) {
      assert.equal(parseName(text).ok, false, JSON.stringify(text));
    }
  });

  it("keeps the zero width joiner that emoji sequences need", () => {
    assert.equal(parseName("👩‍💻 day").ok, true);
  });
});
