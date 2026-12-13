import { apiRequest } from "./client.ts";

/** Options every read function accepts, passed through to apiRequest. */
export interface ReadOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
}

/** Same bound as MAX_ID in the backend's schemas (a PostgreSQL integer). */
export const MAX_ID = 2_147_483_647;
export const MAX_LIMIT = 100;

export type Query = Record<string, string | number | undefined>;

/** Encodes the defined values only; returns "" or "?a=1&b=2". */
export function queryString(query: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/** Throws a RangeError unless `value` is an integer from `min` to `max`. undefined is allowed. */
export function checkInt(name: string, value: number | undefined, min: number, max: number): void {
  if (value === undefined) return;
  if (!Number.isInteger(value) || value < min || value > max) {
    throw new RangeError(`${name} must be an integer from ${min} to ${max}: ${value}`);
  }
}

/** One GET through apiRequest: cookies, timeouts, cancellation and ApiError behave as everywhere. */
export function get<T>(path: string, query: Query, options: ReadOptions): Promise<T> {
  return apiRequest<T>(`${path}${queryString(query)}`, options);
}
