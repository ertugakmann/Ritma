import assert from "node:assert/strict";
import { describe, it, mock } from "node:test";
import { createElement, type ReactNode } from "react";
import { renderToString } from "react-dom/server";
import type { User } from "../../types/auth.ts";
import { ApiError } from "../api/client.ts";
import {
  AUTH_REQUEST_TIMEOUT_MS,
  AuthContext,
  AuthProvider,
  fetchCurrentUser,
  sendLogoutRequest,
  useAuth,
  type AuthContextValue,
} from "./auth-context.ts";

const USER: User = { id: 7, email: "a@example.com", timezone: "Europe/London" };
const ACTIONS = { refreshAuth: async () => {}, logout: async () => {} };

function Probe() {
  const auth = useAuth();
  return createElement("p", null, auth.status === "authenticated" ? `user:${auth.user.email}` : auth.status);
}

describe("useAuth", () => {
  it("fails clearly outside the provider", () => {
    assert.throws(() => renderToString(createElement(Probe)), /useAuth must be used inside <AuthProvider>/);
  });

  it("returns what the context holds, typed by status", () => {
    const value: AuthContextValue = { status: "authenticated", user: USER, ...ACTIONS };
    const html = renderToString(createElement(AuthContext.Provider, { value }, createElement(Probe)));
    assert.match(html, /user:a@example\.com/);
  });

  it("exposes error states with only a reason", () => {
    const value: AuthContextValue = { status: "error", reason: "network", ...ACTIONS };
    function ErrorProbe() {
      const auth = useAuth();
      return createElement("p", null, auth.status === "error" ? auth.reason : "other");
    }
    const html = renderToString(createElement(AuthContext.Provider, { value }, createElement(ErrorProbe)));
    assert.match(html, />network</);
  });
});

describe("AuthProvider", () => {
  const withProvider = (child: ReactNode) => renderToString(createElement(AuthProvider, null, child));

  it("starts in loading, with no user, so server and first client render agree", () => {
    assert.match(withProvider(createElement(Probe)), />loading</);
  });

  it("renders its children and exposes refreshAuth and logout", () => {
    function ActionsProbe() {
      const { refreshAuth, logout } = useAuth();
      return createElement("span", null, `${typeof refreshAuth}/${typeof logout}`);
    }
    const html = withProvider(createElement("div", null, createElement(ActionsProbe), "child"));
    assert.match(html, /function\/function/);
    assert.match(html, /child/);
  });

  it("does not call the network while rendering (effects only run in the browser)", () => {
    const realFetch = globalThis.fetch;
    globalThis.fetch = (() => assert.fail("fetch called during render")) as typeof fetch;
    try {
      withProvider(createElement(Probe));
    } finally {
      globalThis.fetch = realFetch;
    }
  });
});

describe("sendLogoutRequest", () => {
  it("POSTs /auth/logout with the session cookie and no body, and accepts a 204", async () => {
    const realFetch = globalThis.fetch;
    const originalUrl = process.env.NEXT_PUBLIC_API_URL;
    const calls: [string, RequestInit][] = [];
    process.env.NEXT_PUBLIC_API_URL = "https://api.ritma.app";
    globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
      calls.push([String(input), init ?? {}]);
      return new Response(null, { status: 204 });
    }) as typeof fetch;
    try {
      assert.equal(await sendLogoutRequest(), undefined);
      assert.equal(calls.length, 1);
      const [url, init] = calls[0];
      assert.equal(url, "https://api.ritma.app/auth/logout");
      assert.equal(init.method, "POST");
      assert.equal(init.credentials, "include");
      assert.equal(init.body, undefined);
    } finally {
      globalThis.fetch = realFetch;
      if (originalUrl === undefined) delete process.env.NEXT_PUBLIC_API_URL;
      else process.env.NEXT_PUBLIC_API_URL = originalUrl;
    }
  });
});

describe("auth request timeouts", () => {
  const flush = () => new Promise((resolve) => setImmediate(resolve));

  /** Runs `request` against a fetch that never answers, then advances the fake clock. */
  async function hangAndAdvance(request: () => Promise<unknown>, ms: number) {
    const realFetch = globalThis.fetch;
    const originalUrl = process.env.NEXT_PUBLIC_API_URL;
    const signals: AbortSignal[] = [];
    process.env.NEXT_PUBLIC_API_URL = "https://api.ritma.app";
    globalThis.fetch = ((_input: string | URL | Request, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        const signal = init!.signal!;
        signals.push(signal);
        signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
      })) as typeof fetch;
    mock.timers.enable({ apis: ["setTimeout"] });
    try {
      const outcome = request().then(
        () => ({ settled: true, error: null as unknown }),
        (error: unknown) => ({ settled: true, error }),
      );
      await flush();
      mock.timers.tick(ms);
      const raced = await Promise.race([outcome, flush().then(() => ({ settled: false, error: null as unknown }))]);
      return { ...raced, signals };
    } finally {
      mock.timers.reset();
      globalThis.fetch = realFetch;
      if (originalUrl === undefined) delete process.env.NEXT_PUBLIC_API_URL;
      else process.env.NEXT_PUBLIC_API_URL = originalUrl;
    }
  }

  for (const [name, request] of [
    ["/auth/me", () => fetchCurrentUser(new AbortController().signal)],
    ["/auth/logout", () => sendLogoutRequest()],
  ] as const) {
    it(`${name} is still waiting just before the limit`, async () => {
      const { settled, signals } = await hangAndAdvance(request, AUTH_REQUEST_TIMEOUT_MS - 1);
      assert.equal(settled, false);
      assert.equal(signals[0].aborted, false);
    });

    it(`${name} gives up at the limit with a timed-out network error`, async () => {
      const { settled, error, signals } = await hangAndAdvance(request, AUTH_REQUEST_TIMEOUT_MS);
      assert.equal(settled, true);
      assert.ok(error instanceof ApiError);
      assert.equal(error.kind, "network");
      assert.equal(error.timedOut, true);
      assert.equal(signals[0].aborted, true);
    });
  }
});
