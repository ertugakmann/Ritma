type ClassValue = string | false | null | undefined;

/** Joins truthy class names. Enough for our needs without a dependency. */
export function cn(...values: ClassValue[]): string {
  return values.filter(Boolean).join(" ");
}
