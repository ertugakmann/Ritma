import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "./client.ts";
import { ApiConfigError } from "./config.ts";
import { describeLoadError } from "./load-error-message.ts";

const http = (status: number, detail?: string) => new ApiError({ kind: "http", status, detail });

describe("describeLoadError", () => {
  it("never copies backend wording or technical details", () => {
    const text = describeLoadError(http(500, "psycopg2.OperationalError: secret"));
    assert.doesNotMatch(text, /psycopg2|secret/);
    assert.doesNotMatch(describeLoadError(new ApiConfigError("NEXT_PUBLIC_API_URL is not set")), /NEXT_PUBLIC/);
    assert.doesNotMatch(describeLoadError(new Error("stack trace here")), /stack/);
  });

  it("distinguishes outages, timeouts and bad responses", () => {
    assert.match(describeLoadError(new ApiError({ kind: "network", status: null })), /connection/);
    assert.match(describeLoadError(new ApiError({ kind: "network", status: null, timedOut: true })), /too long/);
    assert.match(describeLoadError(new ApiError({ kind: "invalid-response", status: 200 })), /unexpected/);
  });

  it("has a sentence for each common status", () => {
    const texts = [401, 403, 404, 422, 429, 500].map((status) => describeLoadError(http(status)));
    assert.equal(new Set(texts).size, texts.length);
    assert.equal(describeLoadError(http(502)), describeLoadError(http(500)));
  });

  it("never says the user was signed out on a 401", () => {
    assert.doesNotMatch(describeLoadError(http(401)), /signed out|sign in again/i);
  });

  it("handles unknown values", () => {
    assert.match(describeLoadError(undefined), /Something went wrong/);
    assert.match(describeLoadError("x"), /Something went wrong/);
  });
});
