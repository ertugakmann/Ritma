import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "../api/client.ts";
import type { FieldError } from "../api/client.ts";
import { describeProgrammeError, isNotFound } from "./messages.ts";
import type { ProgrammeAction } from "./messages.ts";

const http = (status: number, detail: string | null = null, fieldErrors: FieldError[] = []) =>
  new ApiError({ kind: "http", status, detail, fieldErrors });

describe("describeProgrammeError", () => {
  it("401: asks for a session check and says nothing about the programme", () => {
    const result = describeProgrammeError("activate", http(401));
    assert.equal(result.unauthorized, true);
    assert.equal(result.resync, false);
  });

  it("404: the programme is gone, so the screen should re-read", () => {
    for (const action of ["activate", "archive", "delete", "save-schedule", "rename"] as ProgrammeAction[]) {
      const result = describeProgrammeError(action, http(404, "Programme not found"));
      assert.match(result.message, /no longer exists/);
      assert.equal(result.resync, true);
    }
  });

  it("409 on activate: another active programme must be archived first", () => {
    const result = describeProgrammeError("activate", http(409, "Another programme is already active"));
    assert.match(result.message, /Archive it first/);
    assert.equal(result.resync, true);
  });

  it("409 on activate for an archived programme says so instead", () => {
    const result = describeProgrammeError("activate", http(409, "Archived programmes cannot be activated"));
    assert.match(result.message, /archived/);
    assert.doesNotMatch(result.message, /Archive it first/);
  });

  it("409 on archive, delete and saving each get their own sentence", () => {
    assert.match(describeProgrammeError("archive", http(409)).message, /Only an active programme/);
    assert.match(describeProgrammeError("delete", http(409)).message, /active programme can't be deleted/);
    const save = describeProgrammeError("save-schedule", http(409));
    assert.match(save.message, /archived/);
    assert.match(save.message, /not saved/);
  });

  it("422: tells a bad name, a bad day name and an unknown exercise apart by field", () => {
    const name = [{ field: "name", message: "x" }];
    assert.match(describeProgrammeError("create", http(422, null, name)).message, /name is not valid/);
    assert.match(describeProgrammeError("save-schedule", http(422, null, name)).message, /day name/);
    assert.match(describeProgrammeError("save-schedule", http(422, null, [{ field: "exercise_id", message: "Unknown exercise" }])).message, /no longer available/);
    assert.match(describeProgrammeError("save-schedule", http(422)).message, /not accepted/);
    assert.equal(describeProgrammeError("create", http(422, null, name)).field, "name");
    assert.equal(describeProgrammeError("create", http(409)).field, null);
  });

  it("never shows the backend's own wording", () => {
    const secret = "SELECT * FROM programmes -- internal detail";
    for (const status of [404, 409, 422, 500]) {
      for (const action of ["create", "rename", "activate", "archive", "delete", "save-schedule"] as ProgrammeAction[]) {
        const result = describeProgrammeError(action, http(status, secret, [{ field: "name", message: secret }]));
        assert.ok(!result.message.includes("SELECT"), `${status} ${action}`);
      }
    }
  });

  it("network failures and server errors use the shared wording and keep the edit", () => {
    const network = describeProgrammeError("save-schedule", new ApiError({ kind: "network", status: null }));
    assert.match(network.message, /reach Ritma/);
    assert.equal(network.resync, false);
    assert.match(describeProgrammeError("delete", http(500)).message, /trouble/);
  });

  it("anything else gets a generic sentence", () => {
    assert.equal(describeProgrammeError("create", new Error("boom")).message, "Something went wrong. Please try again.");
  });
});

describe("isNotFound", () => {
  it("is true only for an HTTP 404", () => {
    assert.equal(isNotFound(http(404)), true);
    assert.equal(isNotFound(http(409)), false);
    assert.equal(isNotFound(new ApiError({ kind: "network", status: null })), false);
    assert.equal(isNotFound(new Error("x")), false);
  });
});
