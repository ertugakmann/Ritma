export class ApiConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ApiConfigError";
  }
}

const NOT_SET =
  "NEXT_PUBLIC_API_URL is not set. Add it to .env.local, e.g. NEXT_PUBLIC_API_URL=http://localhost:8000";

/**
 * Validates the backend URL and returns it without a trailing slash.
 * Kept separate from the env lookup so it can be tested with plain strings.
 */
export function normalizeApiBaseUrl(raw: string | undefined): string {
  const value = raw?.trim();
  if (!value) throw new ApiConfigError(NOT_SET);

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new ApiConfigError(
      "NEXT_PUBLIC_API_URL must be an absolute URL such as https://api.ritma.app",
    );
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new ApiConfigError("NEXT_PUBLIC_API_URL must start with http:// or https://");
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new ApiConfigError(
      "NEXT_PUBLIC_API_URL must not contain credentials, a query string or a fragment",
    );
  }
  return `${url.origin}${url.pathname}`.replace(/\/+$/, "");
}

/**
 * The backend base URL for browser-side requests.
 *
 * NEXT_PUBLIC_ variables are inlined at build time, and only when written exactly as
 * `process.env.NEXT_PUBLIC_API_URL`, so do not turn this into a dynamic lookup.
 * Public means visible to every visitor: never put a secret in it.
 */
export function getApiBaseUrl(): string {
  return normalizeApiBaseUrl(process.env.NEXT_PUBLIC_API_URL);
}
