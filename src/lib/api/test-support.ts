/** Shared helpers for the API client tests (test files only; never imported by the app). */
import { afterEach, beforeEach, mock } from "node:test";

const original = process.env.NEXT_PUBLIC_API_URL;
const realFetch = globalThis.fetch;

/** Points the client at a local base URL and restores fetch and the variable after each test. */
export function installApiTestEnv(): void {
  beforeEach(() => {
    process.env.NEXT_PUBLIC_API_URL = "http://localhost:8000";
  });
  afterEach(() => {
    globalThis.fetch = realFetch;
    if (original === undefined) delete process.env.NEXT_PUBLIC_API_URL;
    else process.env.NEXT_PUBLIC_API_URL = original;
  });
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

/** Replaces fetch with a stub that answers every call and records them. */
export function stubFetch(respond: () => Response = () => json({})) {
  const stub = mock.fn(async () => respond());
  globalThis.fetch = stub as unknown as typeof fetch;
  const args = (n: number) => stub.mock.calls[n].arguments as unknown as [unknown, RequestInit | undefined];
  return {
    stub,
    /** The nth request URL (compared through URL, so parameter order never matters). */
    url(n = 0): URL {
      return new URL(String(args(n)[0]));
    },
    init(n = 0): RequestInit {
      return args(n)[1] ?? {};
    },
  };
}

export function query(url: URL): Record<string, string> {
  return Object.fromEntries(url.searchParams);
}
