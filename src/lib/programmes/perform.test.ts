import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "../api/client.ts";
import { activateProgramme, archiveProgramme, createProgramme, deleteProgramme, replaceSchedule } from "../api/programmes.ts";
import { installApiTestEnv, json, stubFetch } from "../api/test-support.ts";
import { createLock } from "../workout/lock.ts";
import { performProgrammeAction } from "./perform.ts";

installApiTestEnv();

const summary = { id: 3, name: "P", status: "draft", created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z" };

describe("performProgrammeAction: duplicate mutations", () => {
  it("sends a rapid double press of Create once", async () => {
    const { stub } = stubFetch(() => json({ ...summary, id: 9 }, 201));
    const lock = createLock();
    const [first, second, third] = await Promise.all([
      performProgrammeAction(lock, "create", () => createProgramme("Strength")),
      performProgrammeAction(lock, "create", () => createProgramme("Strength")),
      performProgrammeAction(lock, "create", () => createProgramme("Strength")),
    ]);
    assert.equal(first.kind, "done");
    assert.equal(second.kind, "busy");
    assert.equal(third.kind, "busy");
    assert.equal(stub.mock.callCount(), 1);
  });

  it("holds a second, different action (activate while a save is running) until the first is over", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    const { stub } = stubFetch(() => json({ ...summary, days: [] }));
    const lock = createLock();
    const saving = performProgrammeAction(lock, "save-schedule", async () => {
      await gate;
      return replaceSchedule(3, { days: [] });
    });
    const activating = await performProgrammeAction(lock, "activate", () => activateProgramme(3));
    assert.equal(activating.kind, "busy");
    assert.equal(stub.mock.callCount(), 0);
    release();
    assert.equal((await saving).kind, "done");
    assert.equal(stub.mock.callCount(), 1);
  });

  it("lets the user try again once a failed action is over", async () => {
    const lock = createLock();
    stubFetch(() => json({ detail: "x" }, 500));
    assert.equal((await performProgrammeAction(lock, "create", () => createProgramme("A"))).kind, "failed");
    stubFetch(() => json(summary, 201));
    assert.equal((await performProgrammeAction(lock, "create", () => createProgramme("A"))).kind, "done");
  });

  it("releases the lock even when the action throws something unexpected", async () => {
    const lock = createLock();
    const outcome = await performProgrammeAction(lock, "delete", async () => {
      throw new Error("boom");
    });
    assert.equal(outcome.kind, "failed");
    assert.equal(lock.busy, false);
  });
});

describe("performProgrammeAction: how backend answers reach the screen", () => {
  const failureOf = async (status: number, detail: string, action: Parameters<typeof performProgrammeAction>[1], call: () => Promise<unknown>) => {
    stubFetch(() => json({ detail }, status));
    const outcome = await performProgrammeAction(createLock(), action, call);
    assert.equal(outcome.kind, "failed");
    return outcome.kind === "failed" ? outcome.failure : assert.fail();
  };

  it("activation conflict: another programme is active, so it says to archive that one first", async () => {
    const failure = await failureOf(409, "Another programme is already active", "activate", () => activateProgramme(3));
    assert.match(failure.message, /Archive it first/);
    assert.equal(failure.resync, true); // the list is re-read, so the blocker becomes visible
  });

  it("activation of an archived programme is refused with its own explanation", async () => {
    const failure = await failureOf(409, "Archived programmes cannot be activated", "activate", () => activateProgramme(3));
    assert.match(failure.message, /archived/);
  });

  it("archive restriction: a draft can't be archived", async () => {
    const failure = await failureOf(409, "Only an active programme can be archived", "archive", () => archiveProgramme(3));
    assert.match(failure.message, /Only an active programme/);
  });

  it("delete restriction: an active programme can't be deleted", async () => {
    const failure = await failureOf(409, "Archive the programme before deleting it", "delete", () => deleteProgramme(3));
    assert.match(failure.message, /Archive it first/);
    assert.equal(failure.resync, true);
  });

  it("delete of a programme that is already gone is a 404 that re-reads the screen", async () => {
    const failure = await failureOf(404, "Programme not found", "delete", () => deleteProgramme(3));
    assert.match(failure.message, /no longer exists/);
    assert.equal(failure.resync, true);
  });

  it("a rejected create name (422) is tied to the name field", async () => {
    stubFetch(() => json({ detail: [{ loc: ["body", "name"], msg: "Name must be 1 to 100 characters", type: "value_error" }] }, 422));
    const outcome = await performProgrammeAction(createLock(), "create", () => createProgramme("x"));
    assert.ok(outcome.kind === "failed");
    assert.equal(outcome.failure.field, "name");
  });

  it("a 401 asks the screen to re-check the session, without a resync", async () => {
    const failure = await failureOf(401, "Not authenticated", "save-schedule", () => replaceSchedule(3, { days: [] }));
    assert.equal(failure.unauthorized, true);
    assert.equal(failure.resync, false);
  });

  it("an outage keeps the screen as it is (no resync), so edits survive to try again", async () => {
    globalThis.fetch = (async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    const outcome = await performProgrammeAction(createLock(), "save-schedule", () => replaceSchedule(3, { days: [] }));
    assert.ok(outcome.kind === "failed");
    assert.equal(outcome.failure.resync, false);
    assert.match(outcome.failure.message, /reach Ritma/);
  });

  it("returns the server's answer on success, not what was sent", async () => {
    stubFetch(() => json({ ...summary, status: "active" }));
    const outcome = await performProgrammeAction(createLock(), "activate", () => activateProgramme(3));
    assert.ok(outcome.kind === "done");
    assert.equal(outcome.value.status, "active");
    assert.ok(!(outcome.value instanceof ApiError));
  });
});
