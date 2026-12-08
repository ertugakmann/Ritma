import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { guardView } from "./guard.ts";

describe("guardView", () => {
  it("renders the app only for a confirmed session", () => {
    assert.equal(guardView("authenticated"), "content");
  });

  it("waits, without content, while the session is being checked", () => {
    assert.equal(guardView("loading"), "checking");
  });

  it("sends only a 401 (or confirmed logout) to /login", () => {
    assert.equal(guardView("unauthenticated"), "redirect");
  });

  it("never redirects or shows content when the check failed", () => {
    assert.equal(guardView("error"), "error");
  });
});
