import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it, mock } from "node:test";
import { ApiError, apiRequest } from "./client.ts";
import { ApiConfigError } from "./config.ts";
import type { User } from "../../types/auth.ts";

const original = process.env.NEXT_PUBLIC_API_URL;
const realFetch = globalThis.fetch;

type FetchArgs = [input: string, init: RequestInit];

/** Replaces fetch with a stub and records every call. */
function stubFetch(respond: (input: string, init: RequestInit) => Response | Promise<Response>) {
  const stub = mock.fn(async (input: string | URL | Request, init?: RequestInit) =>
    respond(String(input), init ?? {}),
  );
  globalThis.fetch = stub as unknown as typeof fetch;
  return {
    stub,
    call(n = 0): FetchArgs {
      const args = stub.mock.calls[n].arguments;
      return [String(args[0]), (args[1] ?? {}) as RequestInit];
    },
  };
}

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    assert.ok(error instanceof ApiError, `expected ApiError, got ${String(error)}`);
    return error;
  }
  assert.fail("expected the request to fail");
}

beforeEach(() => {
  process.env.NEXT_PUBLIC_API_URL = "https://api.ritma.app/";
});

afterEach(() => {
  globalThis.fetch = realFetch;
  if (original === undefined) delete process.env.NEXT_PUBLIC_API_URL;
  else process.env.NEXT_PUBLIC_API_URL = original;
});

describe("request construction", () => {
  it("builds the URL from the configured base, without a double slash", async () => {
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/me");
    assert.equal(call()[0], "https://api.ritma.app/auth/me");
  });

  it("follows a different configured base URL (local development)", async () => {
    process.env.NEXT_PUBLIC_API_URL = "http://localhost:8000";
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/login", { method: "POST", body: {} });
    assert.equal(call()[0], "http://localhost:8000/auth/login");
  });

  it("always sends credentials: include and bypasses caches", async () => {
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/me");
    await apiRequest("/auth/logout", { method: "POST" });
    for (const n of [0, 1]) {
      assert.equal(call(n)[1].credentials, "include");
      assert.equal(call(n)[1].cache, "no-store");
    }
  });

  it("defaults to GET and sends no body or content type", async () => {
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/me");
    const [, init] = call();
    assert.equal(init.method, "GET");
    assert.equal(init.body, undefined);
    assert.deepEqual(init.headers, { Accept: "application/json" });
  });

  it("sends JSON bodies with a JSON content type", async () => {
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/login", { method: "POST", body: { email: "a@example.com", password: "pw" } });
    const [, init] = call();
    assert.equal(init.method, "POST");
    assert.deepEqual(init.headers, { Accept: "application/json", "Content-Type": "application/json" });
    assert.deepEqual(JSON.parse(String(init.body)), { email: "a@example.com", password: "pw" });
  });

  it("never adds an Authorization header or reads tokens from storage", async () => {
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/me");
    assert.ok(!Object.keys(call()[1].headers as Record<string, string>).some((h) => /authorization|cookie/i.test(h)));
  });

  it("refuses absolute and protocol-relative paths so the cookie can't go elsewhere", async () => {
    const { stub } = stubFetch(() => json({}));
    for (const path of ["https://evil.example/x", "//evil.example/x", "auth/me", ""]) {
      await assert.rejects(apiRequest(path), TypeError, path);
    }
    assert.equal(stub.mock.callCount(), 0);
  });

  it("fails with a config error, without calling fetch, when the URL is missing", async () => {
    delete process.env.NEXT_PUBLIC_API_URL;
    const { stub } = stubFetch(() => json({}));
    await assert.rejects(apiRequest("/auth/me"), ApiConfigError);
    assert.equal(stub.mock.callCount(), 0);
  });

  it("passes the abort signal through", async () => {
    const controller = new AbortController();
    const { call } = stubFetch(() => json({}));
    await apiRequest("/auth/me", { signal: controller.signal });
    assert.equal(call()[1].signal, controller.signal);
  });
});

describe("successful responses", () => {
  it("returns parsed JSON typed by the caller", async () => {
    const user: User = { id: 7, email: "a@example.com", timezone: "Europe/London" };
    stubFetch(() => json(user, 200));
    const result = await apiRequest<User>("/auth/me");
    assert.deepEqual(result, user);
  });

  it("accepts other 2xx statuses with a body (201)", async () => {
    stubFetch(() => json({ id: 1, email: "a@example.com", timezone: "UTC" }, 201));
    assert.equal((await apiRequest<User>("/auth/register", { method: "POST", body: {} })).id, 1);
  });

  it("returns undefined for 204 without trying to parse a body", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    assert.equal(await apiRequest("/auth/logout", { method: "POST" }), undefined);
  });

  it("returns undefined for an empty 200", async () => {
    stubFetch(() => new Response("", { status: 200 }));
    assert.equal(await apiRequest("/x"), undefined);
  });

  it("rejects a 2xx that is not valid JSON", async () => {
    for (const response of [
      () => new Response("<html>hi</html>", { status: 200, headers: { "content-type": "text/html" } }),
      () => new Response("{oops", { status: 200, headers: { "content-type": "application/json" } }),
    ]) {
      stubFetch(response);
      const error = await failure(apiRequest("/auth/me"));
      assert.equal(error.kind, "invalid-response");
      assert.equal(error.status, 200);
    }
  });
});

describe("error responses", () => {
  it("preserves the HTTP status and the server's short detail", async () => {
    for (const status of [400, 401, 403, 404, 409, 429, 500, 503]) {
      stubFetch(() => json({ detail: "Some reason" }, status));
      const error = await failure(apiRequest("/x"));
      assert.equal(error.kind, "http");
      assert.equal(error.status, status);
      assert.equal(error.detail, "Some reason");
    }
  });

  it("handles the login 401 and register 409 bodies", async () => {
    stubFetch(() => json({ detail: "Invalid email or password" }, 401));
    const login = await failure(apiRequest("/auth/login", { method: "POST", body: {} }));
    assert.equal(login.status, 401);
    assert.equal(login.detail, "Invalid email or password");

    stubFetch(() => json({ detail: "Could not create the account" }, 409));
    assert.equal((await failure(apiRequest("/auth/register", { method: "POST", body: {} }))).status, 409);
  });

  it("handles non-JSON error bodies without leaking them", async () => {
    for (const [body, type] of [
      ["<html><body>502 Bad Gateway secret-host-7</body></html>", "text/html"],
      ["upstream connect error", "text/plain"],
      ["{not json", "application/json"],
      ["", "text/plain"],
    ]) {
      stubFetch(() => new Response(body, { status: 502, headers: { "content-type": type } }));
      const error = await failure(apiRequest("/x"));
      assert.equal(error.status, 502);
      assert.equal(error.detail, null);
      assert.equal(error.message, "Something went wrong. Please try again.");
      assert.ok(!JSON.stringify(error).includes("secret-host") && !error.message.includes("Bad Gateway"));
    }
  });

  it("ignores a detail that is not a plain string and caps long ones", async () => {
    stubFetch(() => json({ detail: { nested: "object" } }, 400));
    assert.equal((await failure(apiRequest("/x"))).detail, null);
    stubFetch(() => json({ detail: "x".repeat(5000) }, 400));
    assert.equal((await failure(apiRequest("/x"))).detail?.length, 200);
  });

  it("extracts field errors from 422 validation responses", async () => {
    stubFetch(() =>
      json(
        {
          detail: [
            { loc: ["body", "email"], msg: "value is not a valid email address", type: "value_error" },
            { loc: ["body", "password"], msg: "Value error, Password must be 12 to 128 characters", type: "value_error" },
            { loc: ["body"], msg: "", type: "x" },
            "junk",
          ],
        },
        422,
      ),
    );
    const error = await failure(apiRequest("/auth/register", { method: "POST", body: {} }));
    assert.equal(error.status, 422);
    assert.equal(error.detail, null);
    assert.deepEqual(error.fieldErrors, [
      { field: "email", message: "value is not a valid email address" },
      { field: "password", message: "Value error, Password must be 12 to 128 characters" },
    ]);
    assert.equal(error.message, "Some of the information you entered is not valid.");
  });

  it("reads retry timing from the header, or from the body as a fallback", async () => {
    stubFetch(() => json({ detail: "Too many requests." }, 429, { "retry-after": "120" }));
    assert.equal((await failure(apiRequest("/x"))).retryAfterSeconds, 120);
    stubFetch(() => json({ detail: "Too many requests.", retry_after_seconds: 45 }, 429));
    const error = await failure(apiRequest("/x"));
    assert.equal(error.retryAfterSeconds, 45);
    assert.equal(error.message, "Too many attempts. Please wait a moment and try again.");
  });

  it("has safe fixed messages that never contain the request or response", async () => {
    stubFetch(() => json({ detail: "Invalid email or password" }, 401));
    const error = await failure(
      apiRequest("/auth/login", { method: "POST", body: { email: "a@example.com", password: "Hunter2-Passphrase" } }),
    );
    assert.equal(error.message, "You are not signed in.");
    const dump = JSON.stringify({ ...error, message: error.message, stack: undefined });
    assert.ok(!dump.includes("Hunter2") && !dump.includes("a@example.com"));
  });

  it("does not retry or follow up after a failure", async () => {
    const { stub } = stubFetch(() => json({ detail: "Invalid email or password" }, 401));
    await failure(apiRequest("/auth/login", { method: "POST", body: {} }));
    assert.equal(stub.mock.callCount(), 1);
  });
});

describe("network failures", () => {
  it("turns a rejected fetch into a network ApiError", async () => {
    stubFetch(() => {
      throw new TypeError("Failed to fetch https://api.ritma.app/auth/login");
    });
    const error = await failure(apiRequest("/auth/login", { method: "POST", body: { password: "pw-secret" } }));
    assert.equal(error.kind, "network");
    assert.equal(error.status, null);
    assert.equal(error.message, "Could not reach the server. Check your connection and try again.");
    assert.ok(!error.message.includes("ritma.app") && !JSON.stringify(error).includes("pw-secret"));
  });

  it("does not retry after a network failure", async () => {
    const { stub } = stubFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    await failure(apiRequest("/auth/me"));
    assert.equal(stub.mock.callCount(), 1);
  });

  it("rethrows a caller-initiated abort instead of reporting a network error", async () => {
    const controller = new AbortController();
    controller.abort();
    stubFetch(() => {
      throw new DOMException("The operation was aborted.", "AbortError");
    });
    await assert.rejects(
      apiRequest("/auth/me", { signal: controller.signal }),
      (error: unknown) => error instanceof DOMException && error.name === "AbortError",
    );
  });
});

describe("timeouts", () => {
  beforeEach(() => mock.timers.enable({ apis: ["setTimeout"] }));
  afterEach(() => mock.timers.reset());

  /** Lets pending promise callbacks run (setImmediate is not faked). */
  const flush = () => new Promise((resolve) => setImmediate(resolve));

  /** Like a real fetch that never answers: it only settles when its signal aborts. */
  function hangingFetch() {
    const signals: AbortSignal[] = [];
    stubFetch((_input, init) => {
      const signal = init.signal!;
      signals.push(signal);
      return new Promise<Response>((_resolve, reject) => {
        const abort = () => reject(signal.reason ?? new DOMException("aborted", "AbortError"));
        if (signal.aborted) abort();
        else signal.addEventListener("abort", abort, { once: true });
      });
    });
    return signals;
  }

  it("gives up after timeoutMs with a safe network ApiError, and aborts the request", async () => {
    const signals = hangingFetch();
    const pending = apiRequest("/auth/me", { timeoutMs: 15_000 });
    await flush();
    mock.timers.tick(14_999);
    await flush();
    assert.equal(signals[0].aborted, false, "not before the timeout");
    mock.timers.tick(1);
    const error = await failure(pending);
    assert.equal(error.kind, "network");
    assert.equal(error.status, null);
    assert.equal(error.timedOut, true);
    assert.equal(error.message, "The server took too long to respond. Please try again.");
    assert.equal(signals[0].aborted, true, "the request is not left running");
  });

  it("an ordinary network failure is not marked as a timeout", async () => {
    stubFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    const error = await failure(apiRequest("/auth/me", { timeoutMs: 1_000 }));
    assert.equal(error.timedOut, false);
    assert.equal(error.message, "Could not reach the server. Check your connection and try again.");
  });

  it("covers a response body that stalls after the headers arrive", async () => {
    stubFetch((_input, init) => {
      const signal = init.signal!;
      const body = new ReadableStream({
        start(controller) {
          signal.addEventListener("abort", () => controller.error(new DOMException("aborted", "AbortError")));
        },
      });
      return new Response(body, { status: 200, headers: { "content-type": "application/json" } });
    });
    const pending = apiRequest("/auth/me", { timeoutMs: 5_000 });
    await flush();
    mock.timers.tick(5_000);
    const error = await failure(pending);
    assert.equal(error.timedOut, true);
  });

  it("a caller's cancellation is rethrown as-is, never reported as a timeout", async () => {
    const signals = hangingFetch();
    const caller = new AbortController();
    const pending = apiRequest("/auth/me", { signal: caller.signal, timeoutMs: 15_000 });
    await flush();
    caller.abort();
    await assert.rejects(pending, (error: unknown) => error instanceof DOMException && error.name === "AbortError");
    assert.equal(signals[0].aborted, true);
  });

  it("an already-cancelled caller signal aborts at once, without a timeout error", async () => {
    const signals = hangingFetch();
    const caller = new AbortController();
    caller.abort();
    await assert.rejects(
      apiRequest("/auth/me", { signal: caller.signal, timeoutMs: 15_000 }),
      (error: unknown) => error instanceof DOMException && error.name === "AbortError",
    );
    assert.equal(signals[0].aborted, true);
  });

  it("if both happen, the caller's cancellation wins", async () => {
    const signals = hangingFetch();
    const caller = new AbortController();
    const pending = apiRequest("/auth/me", { signal: caller.signal, timeoutMs: 1_000 });
    await flush();
    mock.timers.tick(1_000); // the timer fires and aborts the request...
    caller.abort(); // ...and the caller cancels before the rejection is handled
    await assert.rejects(pending, (error: unknown) => !(error instanceof ApiError));
    assert.equal(signals[0].aborted, true);
  });

  it("clears the timer and the caller listener once the request finishes", async () => {
    let requestSignal: AbortSignal | undefined;
    stubFetch((_input, init) => {
      requestSignal = init.signal!;
      return json({ id: 1 });
    });
    const caller = new AbortController();
    const removed = mock.method(caller.signal, "removeEventListener");
    assert.deepEqual(await apiRequest("/auth/me", { signal: caller.signal, timeoutMs: 1_000 }), { id: 1 });
    assert.equal(removed.mock.callCount(), 1, "the caller listener is removed");
    mock.timers.tick(10_000);
    assert.equal(requestSignal!.aborted, false, "the timer no longer fires");
    caller.abort();
    assert.equal(requestSignal!.aborted, false, "a later caller abort no longer reaches it");
  });

  it("clears the timer when the request fails too", async () => {
    let requestSignal: AbortSignal | undefined;
    stubFetch((_input, init) => {
      requestSignal = init.signal!;
      return json({ detail: "x" }, 500);
    });
    await failure(apiRequest("/auth/me", { timeoutMs: 1_000 }));
    mock.timers.tick(10_000);
    assert.equal(requestSignal!.aborted, false);
  });

  it("without timeoutMs, nothing changes: the caller's own signal is passed through", async () => {
    const { call } = stubFetch(() => json({}));
    const caller = new AbortController();
    await apiRequest("/auth/me", { signal: caller.signal });
    assert.equal(call()[1].signal, caller.signal);
    await apiRequest("/auth/me");
    assert.equal(call(1)[1].signal, undefined);
  });

  for (const bad of [0, -1, Number.NaN, Number.POSITIVE_INFINITY]) {
    it(`rejects an invalid timeoutMs (${bad}) without sending anything`, async () => {
      const { stub } = stubFetch(() => json({}));
      await assert.rejects(apiRequest("/auth/me", { timeoutMs: bad }), TypeError);
      assert.equal(stub.mock.callCount(), 0);
    });
  }
});
