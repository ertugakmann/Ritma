import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { AuthErrorReason } from "../../types/auth.ts";
import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";
import { describeLogoutFailure, describeSessionError } from "./session-messages.ts";

describe("describeSessionError", () => {
  const reasons: AuthErrorReason[] = ["network", "server", "invalid-response", "configuration", "unexpected"];

  it("has a message for every reason", () => {
    for (const reason of reasons) assert.ok(describeSessionError(reason).length > 0);
  });

  it("never tells the user they were signed out", () => {
    for (const reason of reasons) assert.doesNotMatch(describeSessionError(reason), /signed out|log(ged)? ?in again/i);
  });

  it("points to the connection for network errors", () => {
    assert.match(describeSessionError("network"), /connection/);
  });
});

describe("describeLogoutFailure", () => {
  it("without an answer, it claims neither signed in nor signed out", () => {
    for (const error of [
      new ApiError({ kind: "network", status: null }),
      new ApiError({ kind: "network", status: null, timedOut: true }),
    ]) {
      const message = describeLogoutFailure(error);
      assert.equal(message, "We could not confirm that you were signed out. Check your connection and try again.");
      assert.doesNotMatch(message, /still signed in|you are signed out|you have been signed out/i);
    }
  });

  it("never copies backend wording", () => {
    const error = new ApiError({ kind: "http", status: 500, detail: "psycopg.OperationalError at db-7" });
    const message = describeLogoutFailure(error);
    assert.doesNotMatch(message, /db-7|psycopg/);
    assert.equal(message, "We could not sign you out. Please try again.");
  });

  it("handles configuration and unknown errors safely", () => {
    assert.match(describeLogoutFailure(new ApiConfigError("NEXT_PUBLIC_API_URL is not set")), /contact support/);
    assert.doesNotMatch(describeLogoutFailure(new ApiConfigError("NEXT_PUBLIC_API_URL is not set")), /NEXT_PUBLIC/);
    assert.equal(describeLogoutFailure(new Error("secret internals")), "We could not sign you out. Please try again.");
  });
});
