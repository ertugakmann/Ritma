import { parseDecimal } from "./api/decimal.ts";

const dateFormatter = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

/** Formats a calendar date string (YYYY-MM-DD) without timezone drift. */
export function formatCalendarDate(isoDate: string): string {
  return dateFormatter.format(new Date(`${isoDate}T00:00:00Z`));
}

export function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
}

export function formatVolumeKg(kg: number): string {
  return `${new Intl.NumberFormat("en-GB").format(kg)} kg`;
}

const dateWithYearFormatter = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** Like formatCalendarDate, with the year, for dates that may be months or years back. */
export function formatCalendarDateWithYear(isoDate: string): string {
  return dateWithYearFormatter.format(new Date(`${isoDate}T00:00:00Z`));
}

/** Shown instead of a value that is missing or unusable. */
const NO_VALUE = "—";

/**
 * A duration in seconds, split for display next to a unit: whole minutes under an hour
 * ("45", "min"), otherwise hours with one decimal ("1.5", "h"). null means "no value".
 * Rounds to the nearest minute first, so 59.5 minutes or more already reads as 1 h.
 */
export function durationParts(seconds: number | null): { value: string; unit?: string } {
  if (seconds === null) return { value: NO_VALUE };
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return { value: String(minutes), unit: "min" };
  return { value: (Math.round(seconds / 360) / 10).toString(), unit: "h" };
}

// Enough fraction digits that a parsed decimal string is never rounded for display.
const weightFormatter = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 20 });

/**
 * A weight from the API (a decimal string such as "62.50") as kilograms: "62.5 kg", "80 kg".
 * Trailing zeros are dropped; the value itself is never rounded. Missing (null/undefined)
 * and unusable input give "—", never "0 kg" or "NaN kg".
 */
export function formatWeightKg(weight: string | null | undefined): string {
  if (weight === null || weight === undefined) return NO_VALUE;
  try {
    return `${weightFormatter.format(parseDecimal(weight))} kg`;
  } catch {
    return NO_VALUE;
  }
}
