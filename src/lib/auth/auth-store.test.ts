import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import type { AuthState, User } from "../../types/auth.ts";
import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";
import { createAuthStore } from "./auth-store.ts";

const USER: User = { id: 7, email: "a@example.com", timezone: "Europe/London" };

type Fetcher = (signal: AbortSignal) => Promise<unknown>;

/**
 * A fetcher whose calls you resolve by hand, to control ordering. Like real fetch, a call
 * rejects with an AbortError as soon as its signal is aborted.
 */
function manualFetcher() {
  const calls: { signal: AbortSignal; resolve: (v: unknown) => void; reject: (e: unknown) => void }[] = [];
  const fetchUser: Fetcher = (signal) =>
    new Promise((resolve, reject) => {
      calls.push({ signal, resolve, reject });
      signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    });
  return { fetchUser, calls };
}

function sequence(...results: (unknown | Error)[]): Fetcher & { count: () => number } {
  let n = 0;
  const fn = async () => {
    const result = results[Math.min(n++, results.length - 1)];
    if (result instanceof Error) throw result;
    return result;
  };
  return Object.assign(fn, { count: () => n });
}

const httpError = (status: number) => new ApiError({ kind: "http", status });
const settle = () => new Promise((resolve) => setImmediate(resolve));

async function stateAfterStart(fetchUser: Fetcher): Promise<AuthState> {
  const store = createAuthStore(fetchUser);
  store.start();
  await settle();
  return store.getSnapshot();
}

describe("initial state", () => {
  it("is loading, on the client and the server, before anything runs", () => {
    const store = createAuthStore(sequence(USER));
    assert.deepEqual(store.getSnapshot(), { status: "loading" });
    assert.deepEqual(store.getServerSnapshot(), { status: "loading" });
  });

  it("stays loading while /auth/me is pending, then resolves", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    assert.equal(store.getSnapshot().status, "loading");
    calls[0].resolve(USER);
    await settle();
    assert.equal(store.getSnapshot().status, "authenticated");
  });
});

describe("session check results", () => {
  it("authenticated exposes the user", async () => {
    const state = await stateAfterStart(sequence(USER));
    assert.deepEqual(state, { status: "authenticated", user: USER });
  });

  it("keeps only the three safe fields", async () => {
    const state = await stateAfterStart(sequence({ ...USER, token: "secret", password_hash: "x" }));
    assert.equal(state.status, "authenticated");
    assert.deepEqual(state.status === "authenticated" && state.user, USER);
    assert.ok(!JSON.stringify(state).includes("secret"));
  });

  it("401 is unauthenticated", async () => {
    assert.deepEqual(await stateAfterStart(sequence(httpError(401))), { status: "unauthenticated" });
  });

  for (const status of [500, 503, 502, 403, 404, 429]) {
    it(`HTTP ${status} is an error, not a logout`, async () => {
      assert.deepEqual(await stateAfterStart(sequence(httpError(status))), { status: "error", reason: "server" });
    });
  }

  it("a network failure is an error", async () => {
    const state = await stateAfterStart(sequence(new ApiError({ kind: "network", status: null })));
    assert.deepEqual(state, { status: "error", reason: "network" });
  });

  it("a timed-out check is a network error, never unauthenticated", async () => {
    const state = await stateAfterStart(sequence(new ApiError({ kind: "network", status: null, timedOut: true })));
    assert.deepEqual(state, { status: "error", reason: "network" });
  });

  it("an invalid-response ApiError is an error", async () => {
    const state = await stateAfterStart(sequence(new ApiError({ kind: "invalid-response", status: 200 })));
    assert.deepEqual(state, { status: "error", reason: "invalid-response" });
  });

  for (const [label, body] of [
    ["undefined (empty body)", undefined],
    ["null", null],
    ["an empty object", {}],
    ["a string id", { id: "7", email: "a@example.com", timezone: "UTC" }],
    ["a missing email", { id: 7, timezone: "UTC" }],
    ["an array", [USER]],
    ["HTML-ish text", "<html>"],
  ] as const) {
    it(`a 200 with ${label} is an invalid-response error`, async () => {
      assert.deepEqual(await stateAfterStart(sequence(body)), { status: "error", reason: "invalid-response" });
    });
  }

  it("a configuration error is an error", async () => {
    const state = await stateAfterStart(sequence(new ApiConfigError("NEXT_PUBLIC_API_URL is not set")));
    assert.deepEqual(state, { status: "error", reason: "configuration" });
  });

  it("any other thrown value is an unexpected error and loading still resolves", async () => {
    assert.deepEqual(await stateAfterStart(sequence(new TypeError("boom"))), { status: "error", reason: "unexpected" });
  });

  it("never puts raw error details into the state", async () => {
    const error = new ApiError({ kind: "http", status: 500, detail: "SQL exploded at host db-7" });
    const state = await stateAfterStart(sequence(error));
    assert.ok(!JSON.stringify(state).includes("db-7"));
  });

  it("the auth code never touches browser storage or cookies", () => {
    for (const file of [
      "./auth-store.ts",
      "./auth-context.ts",
      "./guard.ts",
      "./session-messages.ts",
      "../../components/auth/use-logout.ts",
      "../../components/auth/auth-guard.tsx",
      "../../components/layout/account-menu.tsx",
    ]) {
      const source = readFileSync(new URL(file, import.meta.url), "utf8");
      assert.doesNotMatch(source, /localStorage|sessionStorage|document\.cookie|indexedDB/);
    }
  });
});

describe("refresh", () => {
  it("rechecks the session and updates the user", async () => {
    const fetchUser = sequence(USER, { ...USER, email: "new@example.com" });
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    const after = await store.refresh();
    assert.deepEqual(after, { status: "authenticated", user: { ...USER, email: "new@example.com" } });
    assert.equal(fetchUser.count(), 2);
  });

  it("moves from unauthenticated to authenticated (the login flow)", async () => {
    const store = createAuthStore(sequence(httpError(401), USER));
    store.start();
    await settle();
    assert.equal(store.getSnapshot().status, "unauthenticated");
    assert.equal((await store.refresh()).status, "authenticated");
  });

  it("recovers from an error state", async () => {
    const store = createAuthStore(sequence(httpError(503), USER));
    store.start();
    await settle();
    assert.equal(store.getSnapshot().status, "error");
    assert.equal((await store.refresh()).status, "authenticated");
  });

  it("a failed refresh does not leave the stale user behind", async () => {
    for (const [failure, expected] of [
      [httpError(500), { status: "error", reason: "server" }],
      [httpError(401), { status: "unauthenticated" }],
      [new ApiError({ kind: "network", status: null }), { status: "error", reason: "network" }],
    ] as const) {
      const store = createAuthStore(sequence(USER, failure));
      store.start();
      await settle();
      assert.equal(store.getSnapshot().status, "authenticated");
      assert.deepEqual(await store.refresh(), expected);
      assert.deepEqual(store.getSnapshot(), expected);
      assert.ok(!("user" in store.getSnapshot()));
    }
  });

  it("does not drop to loading during a refresh", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    calls[0].resolve(USER);
    await settle();
    const pending = store.refresh();
    assert.equal(store.getSnapshot().status, "authenticated");
    calls[1].resolve(USER);
    await pending;
  });

  it("never rejects", async () => {
    const store = createAuthStore(sequence(new Error("boom")));
    await assert.doesNotReject(store.refresh());
  });

  it("an unchanged result keeps the same state object and notifies nobody", async () => {
    const store = createAuthStore(sequence(USER, { ...USER }));
    let notifications = 0;
    store.subscribe(() => notifications++);
    store.start();
    await settle();
    const before = store.getSnapshot();
    await store.refresh();
    assert.equal(store.getSnapshot(), before);
    assert.equal(notifications, 1);
  });

  it("notifies on real changes, and unsubscribed listeners hear nothing", async () => {
    const store = createAuthStore(sequence(USER, httpError(401)));
    let kept = 0;
    let dropped = 0;
    store.subscribe(() => kept++);
    store.subscribe(() => dropped++)();
    store.start();
    await settle();
    await store.refresh();
    assert.equal(kept, 2);
    assert.equal(dropped, 0);
  });
});

describe("concurrency and cleanup", () => {
  it("the newest request wins even if an older one finishes last", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start(); // request 0: started before the login, would say "401"
    const second = store.refresh(); // request 1: after the login
    await settle();
    assert.equal(calls[0].signal.aborted, true); // the stale one was cancelled
    calls[1].resolve(USER);
    await second;
    calls[0].reject(httpError(401)); // the old answer arrives late
    await settle();
    assert.deepEqual(store.getSnapshot(), { status: "authenticated", user: USER });
  });

  it("a stale success cannot overwrite a newer failure", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start();
    const newer = store.refresh();
    await settle();
    calls[1].reject(httpError(401));
    await newer;
    calls[0].resolve(USER);
    await settle();
    assert.deepEqual(store.getSnapshot(), { status: "unauthenticated" });
  });

  it("many simultaneous refreshes end in one consistent state", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    const pending = [store.refresh(), store.refresh(), store.refresh(), store.refresh()];
    await settle();
    assert.equal(calls.length, 4);
    assert.deepEqual(calls.map((c) => c.signal.aborted), [true, true, true, false]);
    calls[3].resolve(USER);
    calls[0].resolve({ ...USER, id: 1 });
    calls[2].reject(httpError(500));
    const results = await Promise.all(pending);
    assert.deepEqual(store.getSnapshot(), { status: "authenticated", user: USER });
    assert.ok(results.every((result) => result === store.getSnapshot()));
  });

  it("stop() cancels the request and ignores its result", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    let notifications = 0;
    store.subscribe(() => notifications++);
    store.start();
    await settle();
    store.stop();
    assert.equal(calls[0].signal.aborted, true);
    calls[0].resolve(USER);
    await settle();
    assert.equal(notifications, 0);
    assert.equal(store.getSnapshot().status, "loading");
  });

  it("a failure arriving after stop() is ignored too", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start();
    store.stop();
    calls[0].reject(httpError(500));
    await settle();
    assert.equal(store.getSnapshot().status, "loading");
  });

  it("refresh() after stop() makes no request", async () => {
    const fetchUser = sequence(USER);
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    store.stop();
    await store.refresh();
    assert.equal(fetchUser.count(), 1);
  });

  it("Strict Mode (mount, unmount, mount) applies exactly one result", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    let notifications = 0;
    store.subscribe(() => notifications++);
    store.start();
    store.stop();
    store.start();
    await settle();
    assert.equal(calls.length, 2);
    assert.equal(calls[0].signal.aborted, true);
    calls[0].resolve({ ...USER, id: 99 }); // the cancelled request answering late
    calls[1].resolve(USER);
    await settle();
    assert.deepEqual(store.getSnapshot(), { status: "authenticated", user: USER });
    assert.equal(notifications, 1);
  });

  it("start() is idempotent: no extra request while one runs or after one finished", async () => {
    const fetchUser = sequence(USER);
    const store = createAuthStore(fetchUser);
    store.start();
    store.start();
    await settle();
    store.start();
    await settle();
    assert.equal(fetchUser.count(), 1);
  });

  it("loading is always resolved, whatever the outcome", async () => {
    for (const outcome of [USER, httpError(401), httpError(500), new TypeError("x"), null]) {
      assert.notEqual((await stateAfterStart(sequence(outcome))).status, "loading");
    }
  });
});

describe("logout", () => {
  /** A logout request you settle by hand, counting how often it was sent. */
  function manualLogout() {
    const sent: { resolve: () => void; reject: (e: unknown) => void }[] = [];
    const send = () =>
      new Promise<void>((resolve, reject) => {
        sent.push({ resolve, reject });
      });
    return { send, sent };
  }

  async function signedIn(fetchUser: Fetcher = sequence(USER)) {
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    assert.equal(store.getSnapshot().status, "authenticated");
    return store;
  }

  it("a confirmed logout is unauthenticated, without asking /auth/me again", async () => {
    const fetchUser = sequence(USER);
    const store = await signedIn(fetchUser);
    await store.logout(async () => undefined); // the API client returns undefined for a 204
    assert.deepEqual(store.getSnapshot(), { status: "unauthenticated" });
    assert.equal(fetchUser.count(), 1);
  });

  for (const [label, failure] of [
    ["a network error", new ApiError({ kind: "network", status: null })],
    ["a timeout", new ApiError({ kind: "network", status: null, timedOut: true })],
    ["a 500", httpError(500)],
    ["a 503", httpError(503)],
    ["a 403 (origin check)", httpError(403)],
    ["an invalid response", new ApiError({ kind: "invalid-response", status: 200 })],
    ["a configuration error", new ApiConfigError("NEXT_PUBLIC_API_URL is not set")],
    ["an unexpected error", new TypeError("boom")],
  ] as const) {
    it(`${label} keeps the user signed in and rejects with the error`, async () => {
      const store = await signedIn();
      const before = store.getSnapshot();
      let notifications = 0;
      store.subscribe(() => notifications++);
      await assert.rejects(store.logout(async () => Promise.reject(failure)), (error) => error === failure);
      assert.equal(store.getSnapshot(), before);
      assert.equal(notifications, 0);
    });
  }

  it("can be retried after a failure", async () => {
    const store = await signedIn();
    const { send, sent } = manualLogout();
    const first = store.logout(send);
    sent[0].reject(httpError(500));
    await assert.rejects(first);
    assert.equal(store.getSnapshot().status, "authenticated");
    const second = store.logout(send);
    assert.equal(sent.length, 2);
    sent[1].resolve();
    await second;
    assert.equal(store.getSnapshot().status, "unauthenticated");
  });

  it("simultaneous calls share one request", async () => {
    const store = await signedIn();
    const { send, sent } = manualLogout();
    const calls = [store.logout(send), store.logout(send), store.logout(send)];
    assert.equal(sent.length, 1);
    sent[0].resolve();
    await Promise.all(calls);
    assert.equal(store.getSnapshot().status, "unauthenticated");
  });

  it("simultaneous calls all see the same failure", async () => {
    const store = await signedIn();
    const { send, sent } = manualLogout();
    const calls = [store.logout(send), store.logout(send)];
    sent[0].reject(httpError(503));
    for (const call of calls) await assert.rejects(call);
    assert.equal(sent.length, 1);
  });

  it("stays authenticated while the request is pending", async () => {
    const store = await signedIn();
    const { send, sent } = manualLogout();
    const pending = store.logout(send);
    await settle();
    assert.equal(store.getSnapshot().status, "authenticated");
    sent[0].resolve();
    await pending;
  });

  it("a session check from before the logout cannot sign the user back in", async () => {
    const { fetchUser, calls } = manualFetcher();
    const store = createAuthStore(fetchUser);
    store.start();
    await settle();
    calls[0].resolve(USER);
    await settle();
    const check = store.refresh(); // still running when the logout succeeds
    await store.logout(async () => undefined);
    assert.equal(calls[1].signal.aborted, true);
    calls[1].resolve(USER); // its answer arrives late
    assert.deepEqual(await check, { status: "unauthenticated" });
    await settle();
    assert.deepEqual(store.getSnapshot(), { status: "unauthenticated" });
  });

  it("a later sign-in works normally", async () => {
    const store = await signedIn(sequence(USER, USER));
    await store.logout(async () => undefined);
    assert.equal((await store.refresh()).status, "authenticated");
  });

  it("a request that throws synchronously does not block later attempts", async () => {
    const store = await signedIn();
    await assert.rejects(
      store.logout(() => {
        throw new TypeError("sync");
      }),
    );
    await store.logout(async () => undefined);
    assert.equal(store.getSnapshot().status, "unauthenticated");
  });
});
