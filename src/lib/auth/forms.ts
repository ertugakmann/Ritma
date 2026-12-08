import { ApiError } from "../api/client.ts";
import { ApiConfigError } from "../api/config.ts";

// Limits mirror backend/app/schemas/auth.py.
export const MIN_PASSWORD_LENGTH = 12;
export const MAX_PASSWORD_LENGTH = 128;
export const MAX_RAW_PASSWORD_LENGTH = 512;
export const MAX_EMAIL_LENGTH = 320;

export type AuthField = "email" | "password" | "confirmPassword" | "timezone";
export type FieldErrors = Partial<Record<AuthField, string>>;

/** What a form shows after a failed submit. Always fixed, safe sentences. */
export interface FormFailure {
  message: string | null;
  fields: FieldErrors;
}

/** Same as the backend: trim and lower-case. */
export function normalizeEmail(value: string): string {
  return value.trim().toLowerCase();
}

/** Length in characters as Python counts them (code points), not UTF-16 units. */
function charCount(value: string): number {
  return [...value].length;
}

function emailError(email: string): string | undefined {
  if (!email) return "Enter your email address.";
  if (email.length > MAX_EMAIL_LENGTH || !/^[^\s@]+@[^\s@]+$/.test(email)) {
    return "Enter a valid email address.";
  }
  return undefined;
}

export function validateLogin(input: { email: string; password: string }): FieldErrors {
  const errors: FieldErrors = {};
  const email = emailError(normalizeEmail(input.email));
  if (email) errors.email = email;
  // No registration rules here: existing passwords must keep working.
  if (!input.password) errors.password = "Enter your password.";
  else if (charCount(input.password) > MAX_RAW_PASSWORD_LENGTH) {
    errors.password = "That password is too long.";
  }
  return errors;
}

export function validateRegister(
  input: { email: string; password: string; confirmPassword: string; timezone: string },
  validTimezones: readonly string[],
): FieldErrors {
  const errors: FieldErrors = {};
  const email = emailError(normalizeEmail(input.email));
  if (email) errors.email = email;

  // The length rule applies after NFKC normalization, like the backend.
  const length = charCount(input.password.normalize("NFKC"));
  if (!input.password) errors.password = "Choose a password.";
  else if (
    charCount(input.password) > MAX_RAW_PASSWORD_LENGTH ||
    length < MIN_PASSWORD_LENGTH ||
    length > MAX_PASSWORD_LENGTH
  ) {
    errors.password = `Use ${MIN_PASSWORD_LENGTH} to ${MAX_PASSWORD_LENGTH} characters.`;
  }

  if (!input.confirmPassword) errors.confirmPassword = "Repeat your password.";
  else if (input.confirmPassword !== input.password) {
    errors.confirmPassword = "The passwords do not match.";
  }

  if (!validTimezones.includes(input.timezone)) errors.timezone = "Choose a valid timezone.";
  return errors;
}

/** Browser-supported IANA zones. "UTC" is added because some engines omit it. */
export function listTimezones(): string[] {
  let zones: string[] = [];
  try {
    zones = Intl.supportedValuesOf("timeZone");
  } catch {
    // very old engine: fall back to UTC plus the browser's own zone below
  }
  const set = new Set(zones);
  set.add("UTC");
  const own = browserTimezone();
  if (own) set.add(own);
  return [...set].sort();
}

/** The browser's zone, or null if it is missing or not an IANA-style name. */
export function browserTimezone(): string | null {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return zone && zone !== "Etc/Unknown" ? zone : null;
  } catch {
    return null;
  }
}

const SERVER_PROBLEM = "Something went wrong on our side. Please try again in a moment.";
const FIELD_MESSAGES: Record<string, string> = {
  email: "Enter a valid email address.",
  timezone: "Choose a valid timezone.",
};

function waitText(seconds: number | null): string {
  if (!seconds) return "Please wait a few minutes and try again.";
  if (seconds < 60) return `Please try again in ${seconds} second${seconds === 1 ? "" : "s"}.`;
  const minutes = Math.ceil(seconds / 60);
  return `Please try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
}

/**
 * Turns anything thrown by a login or registration request into text that is safe to show.
 * Backend wording is never copied through, only the status and field names are used.
 */
export function describeAuthFailure(error: unknown, action: "login" | "register"): FormFailure {
  const fail = (message: string, fields: FieldErrors = {}): FormFailure => ({ message, fields });

  if (error instanceof ApiConfigError) {
    return fail("This app is not set up to reach the server. Please contact support.");
  }
  if (!(error instanceof ApiError)) return fail("Something went wrong. Please try again.");
  if (error.kind === "network") {
    return fail("Could not reach the server. Check your connection and try again.");
  }
  if (error.kind === "invalid-response") return fail(SERVER_PROBLEM);

  switch (error.status) {
    case 401:
      return fail("Invalid email or password.");
    case 409:
      return fail("An account with this email already exists. Try signing in instead.");
    case 422: {
      const fields: FieldErrors = {};
      for (const { field } of error.fieldErrors) {
        if (field === "password" && action === "register") {
          fields.password = `Use ${MIN_PASSWORD_LENGTH} to ${MAX_PASSWORD_LENGTH} characters.`;
        } else if (field in FIELD_MESSAGES) {
          fields[field as AuthField] = FIELD_MESSAGES[field];
        }
      }
      return Object.keys(fields).length > 0
        ? { message: null, fields }
        : fail("Please check the details you entered and try again.");
    }
    case 429:
      return fail(`Too many attempts. ${waitText(error.retryAfterSeconds)}`);
    default:
      return fail(SERVER_PROBLEM); // 500, 503 and anything unexpected
  }
}
