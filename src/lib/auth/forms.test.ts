import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";
import {
  describeAuthFailure,
  listTimezones,
  normalizeEmail,
  validateLogin,
  validateRegister,
} from "./forms.ts";

const ZONES = ["UTC", "Europe/London"];
const good = {
  email: "a@b.co",
  password: "correct horse battery",
  confirmPassword: "correct horse battery",
  timezone: "UTC",
};
const http = (status: number, extra: Partial<ConstructorParameters<typeof ApiError>[0]> = {}) =>
  new ApiError({ kind: "http", status, ...extra });

describe("normalizeEmail", () => {
  it("trims and lower-cases like the backend", () => {
    assert.equal(normalizeEmail("  Ada@Example.COM "), "ada@example.com");
  });
});

describe("validateLogin", () => {
  it("accepts any non-empty password, with no registration rules", () => {
    assert.deepEqual(validateLogin({ email: "a@b.co", password: "x" }), {});
  });
  it("requires both fields", () => {
    const errors = validateLogin({ email: "  ", password: "" });
    assert.ok(errors.email && errors.password);
  });
  it("rejects a malformed email and an over-long password", () => {
    assert.ok(validateLogin({ email: "nope", password: "x" }).email);
    assert.ok(validateLogin({ email: "a@b.co", password: "x".repeat(513) }).password);
    assert.deepEqual(validateLogin({ email: "a@b.co", password: "x".repeat(512) }), {});
  });
});

describe("validateRegister", () => {
  it("accepts valid input", () => assert.deepEqual(validateRegister(good, ZONES), {}));
  it("enforces 12–128 characters, with no composition rules", () => {
    const check = (password: string) =>
      validateRegister({ ...good, password, confirmPassword: password }, ZONES).password;
    assert.ok(check("a".repeat(11)));
    assert.equal(check("a".repeat(12)), undefined);
    assert.equal(check("a".repeat(128)), undefined);
    assert.ok(check("a".repeat(129)));
    assert.ok(check("a".repeat(513)));
  });
  it("counts characters after NFKC normalization", () => {
    // "ﬁ" (U+FB01) normalizes to the two characters "fi": 6 x 2 = 12.
    const password = "ﬁ".repeat(6);
    assert.equal(password.length, 6);
    assert.equal(validateRegister({ ...good, password, confirmPassword: password }, ZONES).password, undefined);
  });
  it("counts astral characters once, like Python", () => {
    const password = "😀".repeat(12);
    assert.equal(validateRegister({ ...good, password, confirmPassword: password }, ZONES).password, undefined);
  });
  it("requires matching confirmation", () => {
    assert.ok(validateRegister({ ...good, confirmPassword: "different password!" }, ZONES).confirmPassword);
    assert.ok(validateRegister({ ...good, confirmPassword: "" }, ZONES).confirmPassword);
  });
  it("rejects a timezone that is not in the list", () => {
    assert.ok(validateRegister({ ...good, timezone: "Mars/Base" }, ZONES).timezone);
    assert.ok(validateRegister({ ...good, timezone: "" }, ZONES).timezone);
  });
});

describe("listTimezones", () => {
  it("includes UTC, is sorted and has no duplicates", () => {
    const zones = listTimezones();
    assert.ok(zones.includes("UTC"));
    assert.equal(new Set(zones).size, zones.length);
    assert.deepEqual(zones, [...zones].sort());
  });
});

describe("describeAuthFailure", () => {
  it("401 is a generic credentials message", () => {
    assert.equal(describeAuthFailure(http(401, { detail: "Invalid email or password" }), "login").message, "Invalid email or password.");
  });
  it("409 says the account exists", () => {
    assert.match(describeAuthFailure(http(409), "register").message ?? "", /already exists/);
  });
  it("422 maps known fields to fixed messages and never copies backend text", () => {
    const error = http(422, {
      fieldErrors: [
        { field: "email", message: "SECRET internal text" },
        { field: "password", message: "SECRET internal text" },
        { field: "weird", message: "SECRET" },
      ],
    });
    const result = describeAuthFailure(error, "register");
    assert.equal(result.message, null);
    assert.ok(result.fields.email && result.fields.password);
    assert.ok(!JSON.stringify(result).includes("SECRET"));
  });
  it("422 without a known field gives a general message; login never gets password rules", () => {
    assert.ok(describeAuthFailure(http(422), "register").message);
    const login = describeAuthFailure(http(422, { fieldErrors: [{ field: "password", message: "x" }] }), "login");
    assert.equal(login.fields.password, undefined);
    assert.ok(login.message);
  });
  it("429 includes retry timing when known", () => {
    assert.match(describeAuthFailure(http(429, { retryAfterSeconds: 30 }), "login").message ?? "", /30 seconds/);
    assert.match(describeAuthFailure(http(429, { retryAfterSeconds: 61 }), "login").message ?? "", /2 minutes/);
    assert.match(describeAuthFailure(http(429, { retryAfterSeconds: 1 }), "login").message ?? "", /1 second\./);
    assert.match(describeAuthFailure(http(429), "login").message ?? "", /few minutes/);
  });
  it("500, 503 and other statuses are one generic server message", () => {
    const messages = [500, 503, 418].map((s) => describeAuthFailure(http(s, { detail: "SECRET" }), "login").message);
    assert.equal(new Set(messages).size, 1);
    assert.ok(!messages[0]?.includes("SECRET"));
  });
  it("network, invalid-response, config and unknown errors are safe", () => {
    assert.match(describeAuthFailure(new ApiError({ kind: "network", status: null }), "login").message ?? "", /connection/);
    assert.ok(describeAuthFailure(new ApiError({ kind: "invalid-response", status: 200 }), "login").message);
    assert.ok(describeAuthFailure(new ApiConfigError("SECRET"), "login").message);
    const unknown = describeAuthFailure(new Error("SECRET password=hunter2"), "login");
    assert.ok(!JSON.stringify(unknown).includes("SECRET"));
  });
});
