import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement, type ReactNode } from "react";
import { renderToString } from "react-dom/server";
import type { User } from "../../types/auth.ts";
import { AuthContext, AuthProvider, useAuth, type AuthContextValue } from "./auth-context.ts";

const USER: User = { id: 7, email: "a@example.com", timezone: "Europe/London" };

function Probe() {
  const auth = useAuth();
  return createElement("p", null, auth.status === "authenticated" ? `user:${auth.user.email}` : auth.status);
}

describe("useAuth", () => {
  it("fails clearly outside the provider", () => {
    assert.throws(() => renderToString(createElement(Probe)), /useAuth must be used inside <AuthProvider>/);
  });

  it("returns what the context holds, typed by status", () => {
    const value: AuthContextValue = { status: "authenticated", user: USER, refreshAuth: async () => {} };
    const html = renderToString(createElement(AuthContext.Provider, { value }, createElement(Probe)));
    assert.match(html, /user:a@example\.com/);
  });

  it("exposes error states with only a reason", () => {
    const value: AuthContextValue = { status: "error", reason: "network", refreshAuth: async () => {} };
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

  it("renders its children and exposes refreshAuth", () => {
    function RefreshProbe() {
      const { refreshAuth } = useAuth();
      return createElement("span", null, typeof refreshAuth);
    }
    const html = withProvider(createElement("div", null, createElement(RefreshProbe), "child"));
    assert.match(html, /function/);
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
