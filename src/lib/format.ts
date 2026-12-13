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
