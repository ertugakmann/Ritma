import { getApiBaseUrl } from "./config.ts";

export type ApiErrorKind =
  /**
   * The request never got a usable HTTP response (offline, DNS, CORS block, server down),
   * or did not finish within `timeoutMs` (then `timedOut` is true).
   */
  | "network"
  /** The server answered with a non-2xx status. */
  | "http"
  /** A 2xx answer that wasn't the JSON we expected. */
  | "invalid-response";

export interface FieldError {
  /** The request field, e.g. "email" (validation errors only). */
  field: string;
  message: string;
}

interface ApiErrorInit {
  kind: ApiErrorKind;
  status: number | null;
  detail?: string | null;
  fieldErrors?: FieldError[];
  retryAfterSeconds?: number | null;
  timedOut?: boolean;
}

const DEFAULT_MESSAGES = {
  network: "Could not reach the server. Check your connection and try again.",
  timeout: "The server took too long to respond. Please try again.",
  "invalid-response": "The server sent an unexpected response. Please try again.",
  unauthenticated: "You are not signed in.",
  validation: "Some of the information you entered is not valid.",
  tooManyRequests: "Too many attempts. Please wait a moment and try again.",
  unavailable: "The service is busy right now. Please try again shortly.",
  generic: "Something went wrong. Please try again.",
} as const;

function defaultMessage(kind: ApiErrorKind, status: number | null, timedOut: boolean): string {
  if (kind === "network") return timedOut ? DEFAULT_MESSAGES.timeout : DEFAULT_MESSAGES.network;
  if (kind === "invalid-response") return DEFAULT_MESSAGES["invalid-response"];
  if (status === 401) return DEFAULT_MESSAGES.unauthenticated;
  if (status === 422) return DEFAULT_MESSAGES.validation;
  if (status === 429) return DEFAULT_MESSAGES.tooManyRequests;
  if (status === 503) return DEFAULT_MESSAGES.unavailable;
  return DEFAULT_MESSAGES.generic;
}

/**
 * Every failed request becomes one of these.
 * `message` is a fixed, safe sentence you can show to users. `detail` is the server's own
 * short explanation when it sent a plain string (our API's are deliberately generic, e.g.
 * "Invalid email or password"); response bodies are otherwise never copied into errors.
 */
export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  /** HTTP status, or null when there was no HTTP response. */
  readonly status: number | null;
  readonly detail: string | null;
  readonly fieldErrors: FieldError[];
  readonly retryAfterSeconds: number | null;
  /** True when the request was cancelled by its own `timeoutMs`. Always a "network" error. */
  readonly timedOut: boolean;

  constructor(init: ApiErrorInit) {
    super(defaultMessage(init.kind, init.status, init.timedOut ?? false));
    this.name = "ApiError";
    this.kind = init.kind;
    this.status = init.status;
    this.detail = init.detail ?? null;
    this.fieldErrors = init.fieldErrors ?? [];
    this.retryAfterSeconds = init.retryAfterSeconds ?? null;
    this.timedOut = init.timedOut ?? false;
  }
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON. Omit for requests without a body. */
  body?: unknown;
  signal?: AbortSignal;
  /**
   * Gives up after this many milliseconds (covering the response body too): the request
   * is aborted and the call rejects with a "network" ApiError whose `timedOut` is true.
   * Omit for no timeout. A cancellation through `signal` is still rethrown as-is.
   */
  timeoutMs?: number;
}

const MAX_TEXT = 200;

/**
 * Joins the caller's signal with a timer. The returned signal aborts on whichever comes
 * first. `cleanup()` must run once the request is finished.
 */
function withTimeout(callerSignal: AbortSignal | undefined, timeoutMs: number | undefined) {
  if (timeoutMs === undefined) {
    return { signal: callerSignal, timedOut: () => false, cleanup: () => {} };
  }
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new TypeError(`timeoutMs must be a positive number: ${timeoutMs}`);
  }
  const controller = new AbortController();
  let fired = false;
  const timer = setTimeout(() => {
    fired = true;
    controller.abort();
  }, timeoutMs);
  const onCallerAbort = () => controller.abort(callerSignal?.reason);
  if (callerSignal?.aborted) onCallerAbort();
  else callerSignal?.addEventListener("abort", onCallerAbort, { once: true });

  return {
    signal: controller.signal,
    // A caller's cancellation always wins: it is never reported as a timeout.
    timedOut: () => fired && !callerSignal?.aborted,
    cleanup: () => {
      clearTimeout(timer);
      callerSignal?.removeEventListener("abort", onCallerAbort);
    },
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function shortText(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim().slice(0, MAX_TEXT) : null;
}

function parseFieldErrors(detail: unknown): FieldError[] {
  if (!Array.isArray(detail)) return [];
  const errors: FieldError[] = [];
  for (const item of detail) {
    if (!isRecord(item) || !Array.isArray(item.loc)) continue;
    const field = item.loc[item.loc.length - 1];
    const message = shortText(item.msg);
    if (typeof field === "string" && message) errors.push({ field, message });
  }
  return errors;
}

function parseRetryAfter(response: Response, body: unknown): number | null {
  const header = Number(response.headers.get("retry-after"));
  if (Number.isFinite(header) && header > 0) return Math.ceil(header);
  const fromBody = isRecord(body) ? body.retry_after_seconds : undefined;
  return typeof fromBody === "number" && fromBody > 0 ? Math.ceil(fromBody) : null;
}

async function readText(response: Response): Promise<string> {
  try {
    return await response.text();
  } catch {
    return ""; // a body that can't be read is treated as empty
  }
}

function isJson(response: Response): boolean {
  return response.headers.get("content-type")?.includes("json") ?? false;
}

function parseJson(text: string): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch {
    return { ok: false };
  }
}

async function toHttpError(response: Response): Promise<ApiError> {
  // HTML error pages and other non-JSON bodies are ignored on purpose.
  const text = await readText(response);
  const parsed = isJson(response) && text ? parseJson(text) : { ok: false as const };
  const body = parsed.ok ? parsed.value : undefined;
  const detail = isRecord(body) ? body.detail : undefined;
  return new ApiError({
    kind: "http",
    status: response.status,
    detail: shortText(detail),
    fieldErrors: parseFieldErrors(detail),
    retryAfterSeconds: parseRetryAfter(response, body),
  });
}

/**
 * Calls the backend with the session cookie (credentials: "include") and returns the
 * parsed JSON, or undefined for an empty body such as 204.
 *
 * It never retries and never redirects: callers decide what a 401 means.
 * Rejects with ApiError for failed requests, and with ApiConfigError when
 * NEXT_PUBLIC_API_URL is missing or invalid.
 */
export async function apiRequest<T = void>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  // Only same-backend paths: an absolute or protocol-relative URL would send the
  // session cookie somewhere else.
  if (!path.startsWith("/") || path.startsWith("//")) {
    throw new TypeError(`API path must start with a single "/": ${path}`);
  }
  const url = `${getApiBaseUrl()}${path}`;

  const headers: Record<string, string> = { Accept: "application/json" };
  const init: RequestInit = {
    method: options.method ?? "GET",
    headers,
    credentials: "include",
    cache: "no-store",
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }

  const timeout = withTimeout(options.signal, options.timeoutMs);
  init.signal = timeout.signal;
  const timeoutError = () => new ApiError({ kind: "network", status: null, timedOut: true });
  try {
    let response: Response;
    try {
      response = await fetch(url, init);
    } catch (error) {
      if (options.signal?.aborted) throw error; // the caller cancelled: not a failure to report
      if (timeout.timedOut()) throw timeoutError();
      throw new ApiError({ kind: "network", status: null });
    }

    // An error status is reported as such even if its body was cut short by the timeout.
    if (!response.ok) throw await toHttpError(response);
    if (response.status === 204 || response.status === 205) return undefined as T;

    const text = await readText(response);
    if (timeout.timedOut()) throw timeoutError(); // the body read was aborted part-way
    if (text === "") return undefined as T; // e.g. an empty 200
    const parsed = isJson(response) ? parseJson(text) : { ok: false as const };
    if (!parsed.ok) throw new ApiError({ kind: "invalid-response", status: response.status });
    return parsed.value as T;
  } finally {
    timeout.cleanup();
  }
}
