import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createLock } from "./lock.ts";

describe("createLock", () => {
  it("runs one action at a time and ignores presses while it runs", async () => {
    const lock = createLock();
    let runs = 0;
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    const first = lock.run(async () => {
      runs++;
      await gate;
      return "first";
    });
    assert.equal(lock.busy, true);
    assert.equal(await lock.run(async () => (runs++, "second")), undefined);
    release();
    assert.equal(await first, "first");
    assert.equal(runs, 1);
    assert.equal(lock.busy, false);
  });

  it("is released after a failure, and the failure still reaches the caller", async () => {
    const lock = createLock();
    await assert.rejects(lock.run(async () => Promise.reject(new Error("no"))), /no/);
    assert.equal(lock.busy, false);
    assert.equal(await lock.run(async () => "again"), "again");
  });
});
