import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ProgrammeResponse, ProgrammeStatus } from "../../types/workouts.ts";
import { blockingActiveProgramme, groupProgrammes, programmeCapabilities } from "./status.ts";

const programme = (id: number, status: ProgrammeStatus): ProgrammeResponse => ({
  id, name: `P${id}`, status, created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z",
});

describe("programmeCapabilities", () => {
  it("a draft can be edited, activated and deleted, but not archived", () => {
    assert.deepEqual(programmeCapabilities("draft"), { editSchedule: true, activate: true, archive: false, delete: true });
  });

  it("an active programme can be edited and archived, but never deleted or activated again", () => {
    assert.deepEqual(programmeCapabilities("active"), { editSchedule: true, activate: false, archive: true, delete: false });
  });

  it("an archived programme can only be deleted: not activated, edited or archived again", () => {
    assert.deepEqual(programmeCapabilities("archived"), { editSchedule: false, activate: false, archive: false, delete: true });
  });
});

describe("blockingActiveProgramme", () => {
  it("is the active programme when activating a different one", () => {
    const list = [programme(3, "draft"), programme(2, "active"), programme(1, "archived")];
    assert.equal(blockingActiveProgramme(list, 3)?.id, 2);
  });

  it("is null when nothing is active", () => {
    assert.equal(blockingActiveProgramme([programme(3, "draft"), programme(1, "archived")], 3), null);
  });

  it("does not count the programme itself", () => {
    assert.equal(blockingActiveProgramme([programme(2, "active")], 2), null);
  });
});

describe("groupProgrammes", () => {
  it("splits by status and keeps each group in the order given", () => {
    const list = [programme(6, "draft"), programme(5, "archived"), programme(4, "active"), programme(3, "draft"), programme(2, "archived")];
    const groups = groupProgrammes(list);
    assert.deepEqual(groups.active.map((p) => p.id), [4]);
    assert.deepEqual(groups.drafts.map((p) => p.id), [6, 3]);
    assert.deepEqual(groups.archived.map((p) => p.id), [5, 2]);
  });

  it("gives three empty groups for an empty list", () => {
    assert.deepEqual(groupProgrammes([]), { active: [], drafts: [], archived: [] });
  });
});
