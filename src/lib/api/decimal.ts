/**
 * The API sends weights and volumes as two-decimal strings ("80.00") so they are exact.
 * These helpers turn them into numbers for charts and display, and refuse anything else
 * instead of guessing: an invalid value is never turned into 0 or NaN.
 *
 * A JS number is exact for these values: two decimals up to the safe-integer limit
 * (about 9 trillion kg), and parseDecimal rejects anything beyond that.
 */

export class InvalidDecimalError extends Error {
  constructor(value: unknown) {
    super(`Not a valid decimal string: ${JSON.stringify(value)}`);
    this.name = "InvalidDecimalError";
  }
}

/** Optional sign, digits, optional fraction. No exponent, spaces, "NaN", "Infinity" or "1,5". */
const DECIMAL = /^-?\d+(\.\d+)?$/;

/** Parses a required decimal string. Throws InvalidDecimalError for anything else. */
export function parseDecimal(value: unknown): number {
  if (typeof value !== "string" || !DECIMAL.test(value)) throw new InvalidDecimalError(value);
  const number = Number(value);
  // Past the safe-integer range the digits could no longer be represented exactly.
  if (!Number.isFinite(number) || Math.abs(number) > Number.MAX_SAFE_INTEGER) {
    throw new InvalidDecimalError(value);
  }
  return number === 0 ? 0 : number; // "-0.00" -> 0
}

/** Like parseDecimal, but null means "no value" and stays null. undefined is invalid. */
export function parseNullableDecimal(value: unknown): number | null {
  return value === null ? null : parseDecimal(value);
}
