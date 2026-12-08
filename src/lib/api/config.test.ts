import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { ApiConfigError, getApiBaseUrl, normalizeApiBaseUrl } from "./config.ts";

describe("normalizeApiBaseUrl", () => {
  it("accepts local development and production URLs", () => {
    assert.equal(normalizeApiBaseUrl("http://localhost:8000"), "http://localhost:8000");
    assert.equal(normalizeApiBaseUrl("https://api.ritma.app"), "https://api.ritma.app");
  });

  it("removes trailing slashes consistently", () => {
    assert.equal(normalizeApiBaseUrl("https://api.ritma.app/"), "https://api.ritma.app");
    assert.equal(normalizeApiBaseUrl("https://api.ritma.app///"), "https://api.ritma.app");
    assert.equal(normalizeApiBaseUrl("http://localhost:8000/"), "http://localhost:8000");
  });

  it("ignores surrounding whitespace and keeps a path prefix", () => {
    assert.equal(normalizeApiBaseUrl("  https://api.ritma.app  "), "https://api.ritma.app");
    assert.equal(normalizeApiBaseUrl("https://ritma.app/api/"), "https://ritma.app/api");
  });

  it("fails clearly when missing", () => {
    for (const value of [undefined, "", "   "]) {
      assert.throws(
        () => normalizeApiBaseUrl(value),
        (error: unknown) =>
          error instanceof ApiConfigError && error.message.includes("NEXT_PUBLIC_API_URL is not set"),
      );
    }
  });

  it("rejects values that are not a plain http(s) base URL", () => {
    for (const value of [
      "api.ritma.app",
      "/relative",
      "ftp://api.ritma.app",
      "javascript:alert(1)",
      "https://user:pw@api.ritma.app",
      "https://api.ritma.app?x=1",
      "https://api.ritma.app#frag",
    ]) {
      assert.throws(() => normalizeApiBaseUrl(value), ApiConfigError, value);
    }
  });

  it("never echoes a rejected value (it could contain credentials)", () => {
    assert.throws(
      () => normalizeApiBaseUrl("https://user:secret@api.ritma.app"),
      (error: unknown) => error instanceof Error && !error.message.includes("secret"),
    );
  });
});

describe("getApiBaseUrl", () => {
  const original = process.env.NEXT_PUBLIC_API_URL;
  afterEach(() => {
    if (original === undefined) delete process.env.NEXT_PUBLIC_API_URL;
    else process.env.NEXT_PUBLIC_API_URL = original;
  });

  it("reads NEXT_PUBLIC_API_URL", () => {
    process.env.NEXT_PUBLIC_API_URL = "http://localhost:8000/";
    assert.equal(getApiBaseUrl(), "http://localhost:8000");
  });

  it("throws a clear error when the variable is not set", () => {
    delete process.env.NEXT_PUBLIC_API_URL;
    assert.throws(() => getApiBaseUrl(), ApiConfigError);
  });
});
