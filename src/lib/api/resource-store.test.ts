import assert from "node:assert/strict";
import { describe, it, mock } from "node:test";
import { ApiError } from "./client.ts";
import { createResourceStore, isUnauthorized } from "./resource-store.ts";

/** A promise the test settles by hand. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));
const http = (status: number) => new ApiError({ kind: "http", status });

describe("createResourceStore", () => {
  it("starts in loading and never has stale data", () => {
    const store = createResourceStore(async () => 1, () => {});
    assert.deepEqual(store.getSnapshot(), { status: "loading" });
    assert.deepEqual(store.getServerSnapshot(), { status: "loading" });
  });

  it("loads data and notifies subscribers", async () => {
    const store = createResourceStore(async () => ({ n: 1 }), () => {});
    const listener = mock.fn();
    store.subscribe(listener);
    store.start();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: { n: 1 } });
    assert.equal(listener.mock.callCount(), 1);
  });

  it("does not notify after unsubscribing", async () => {
    const store = createResourceStore(async () => 1, () => {});
    const listener = mock.fn();
    store.subscribe(listener)();
    store.start();
    await flush();
    assert.equal(listener.mock.callCount(), 0);
  });

  it("passes an abort signal to the loader", async () => {
    let seen: AbortSignal | undefined;
    const store = createResourceStore(async (signal) => {
      seen = signal;
      return 1;
    }, () => {});
    store.start();
    await flush();
    assert.ok(seen instanceof AbortSignal);
  });

  it("reports a failed request and keeps the error", async () => {
    const error = http(500);
    const store = createResourceStore(async () => { throw error; }, () => {});
    store.start();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "error", error });
  });

  it("retry goes back to loading, then succeeds", async () => {
    let calls = 0;
    const store = createResourceStore(async () => {
      if (++calls === 1) throw new ApiError({ kind: "network", status: null });
      return "ok";
    }, () => {});
    store.start();
    await flush();
    assert.equal(store.getSnapshot().status, "error");
    store.retry();
    assert.equal(store.getSnapshot().status, "loading");
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "ok" });
    assert.equal(calls, 2);
  });

  it("does not start twice while a request is running", async () => {
    const load = mock.fn(async () => 1);
    const store = createResourceStore(load, () => {});
    store.start();
    store.start();
    await flush();
    assert.equal(load.mock.callCount(), 1);
  });
});

describe("cancellation and stale results", () => {
  it("stop() aborts the request and ignores its late answer", async () => {
    const pending = deferred<string>();
    let signal!: AbortSignal;
    const store = createResourceStore((s) => { signal = s; return pending.promise; }, () => {});
    store.start();
    store.stop();
    assert.equal(signal.aborted, true);
    pending.resolve("late");
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "loading" });
  });

  it("ignores an abort rejection after stop()", async () => {
    const onUnauthorized = mock.fn();
    const store = createResourceStore((signal) => new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
    }), onUnauthorized);
    store.start();
    store.stop();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "loading" });
    assert.equal(onUnauthorized.mock.callCount(), 0);
  });

  it("survives Strict Mode's mount, unmount, mount", async () => {
    const load = mock.fn(async () => "data");
    const store = createResourceStore(load, () => {});
    store.start();
    store.stop();
    store.start();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "data" });
    assert.equal(load.mock.callCount(), 2);
  });

  it("reads again when the screen comes back after stop(), instead of showing old data", async () => {
    let calls = 0;
    const store = createResourceStore(async () => `data ${++calls}`, () => {});
    store.start();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "data 1" });
    store.stop(); // hidden by the router, state kept
    store.start(); // shown again
    assert.deepEqual(store.getSnapshot(), { status: "loading" });
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "data 2" });
  });

  it("an error is also cleared when the screen comes back", async () => {
    let fail = true;
    const store = createResourceStore(async () => {
      if (fail) throw http(500);
      return "ok";
    }, () => {});
    store.start();
    await flush();
    assert.equal(store.getSnapshot().status, "error");
    store.stop();
    fail = false;
    store.start();
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "ok" });
  });

  it("an older request cannot overwrite a newer one", async () => {
    const first = deferred<string>();
    const second = deferred<string>();
    const answers = [first, second];
    const signals: AbortSignal[] = [];
    const store = createResourceStore((signal) => {
      signals.push(signal);
      return answers[signals.length - 1].promise;
    }, () => {});
    store.start();
    store.retry(); // the second request supersedes the first
    assert.equal(signals[0].aborted, true);
    second.resolve("new");
    await flush();
    first.resolve("old"); // arrives after the newer answer
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "new" });
  });

  it("a stale failure cannot replace a newer success or trigger a session check", async () => {
    const first = deferred<string>();
    const onUnauthorized = mock.fn();
    let n = 0;
    const store = createResourceStore(() => (++n === 1 ? first.promise : Promise.resolve("fresh")), onUnauthorized);
    store.start();
    store.retry();
    await flush();
    first.reject(http(401));
    await flush();
    assert.deepEqual(store.getSnapshot(), { status: "success", data: "fresh" });
    assert.equal(onUnauthorized.mock.callCount(), 0);
  });

  it("retry() after stop() does nothing", async () => {
    const load = mock.fn(async () => 1);
    const store = createResourceStore(load, () => {});
    store.start();
    await flush();
    store.stop();
    store.retry();
    await flush();
    assert.equal(load.mock.callCount(), 1);
  });
});

describe("401 handling", () => {
  it("re-checks the session once, and shows the error without retrying", async () => {
    const onUnauthorized = mock.fn(async () => {});
    const load = mock.fn(async () => { throw http(401); });
    const store = createResourceStore(load, onUnauthorized);
    store.start();
    await flush();
    assert.equal(onUnauthorized.mock.callCount(), 1);
    assert.equal(load.mock.callCount(), 1); // no automatic retry, so no refresh loop
    assert.equal(store.getSnapshot().status, "error");
  });

  it("a manual retry that is answered 401 again checks the session again", async () => {
    const onUnauthorized = mock.fn();
    const store = createResourceStore(async () => { throw http(401); }, onUnauthorized);
    store.start();
    await flush();
    store.retry();
    await flush();
    assert.equal(onUnauthorized.mock.callCount(), 2);
  });

  it("other failures never touch the session", async () => {
    const failures = [
      http(403), http(404), http(422), http(429), http(500), http(503),
      new ApiError({ kind: "network", status: null }),
      new ApiError({ kind: "network", status: null, timedOut: true }),
      new ApiError({ kind: "invalid-response", status: 200 }),
      new TypeError("boom"),
    ];
    for (const failure of failures) {
      const onUnauthorized = mock.fn();
      const store = createResourceStore(async () => { throw failure; }, onUnauthorized);
      store.start();
      await flush();
      assert.equal(store.getSnapshot().status, "error");
      assert.equal(onUnauthorized.mock.callCount(), 0, String(failure));
    }
  });

  it("a failing session check does not break the store", async () => {
    const store = createResourceStore(async () => { throw http(401); }, async () => { throw new Error("x"); });
    store.start();
    await flush();
    assert.equal(store.getSnapshot().status, "error");
  });

  it("isUnauthorized is true only for an HTTP 401", () => {
    assert.equal(isUnauthorized(http(401)), true);
    assert.equal(isUnauthorized(http(403)), false);
    assert.equal(isUnauthorized(new ApiError({ kind: "network", status: null })), false);
    assert.equal(isUnauthorized(new Error("401")), false);
  });
});
