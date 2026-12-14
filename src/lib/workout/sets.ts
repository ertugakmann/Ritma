import { MAX_SETS_PER_ENTRY } from "../api/sessions.ts";
import type { SessionSetInput, WorkoutSetResponse } from "../../types/workouts.ts";

/**
 * Turning what the user types into set values the backend accepts, and building the COMPLETE sets
 * list that PUT .../sets needs. Nothing here rounds: a weight the backend would refuse (more than
 * two decimals, above 9999.99) is reported, never trimmed.
 */

export const MAX_REPS = 100;
export const MAX_WEIGHT_TEXT = "9999.99";

export type Parsed<T> = { ok: true; value: T } | { ok: false; message: string };

/** Whole reps, 0-100 (0 = a failed attempt). Required. */
export function parseRepsInput(text: string): Parsed<number> {
  const value = text.trim();
  if (value === "") return { ok: false, message: "Enter the reps." };
  if (!/^\d{1,3}$/.test(value)) return { ok: false, message: "Reps must be a whole number." };
  const reps = Number(value);
  if (reps > MAX_REPS) return { ok: false, message: `Reps can be at most ${MAX_REPS}.` };
  return { ok: true, value: reps };
}

/**
 * Weight in kg, optional: blank means "bodyweight / not recorded" (null). Otherwise digits with at
 * most two decimals, 0 to 9999.99. A comma is accepted as the decimal separator. The result is a
 * canonical decimal STRING built from the digits typed (never through a float), so 62.5 stays
 * "62.5" and 0.1 + 0.2 style errors cannot happen.
 */
export function parseWeightInput(text: string): Parsed<string | null> {
  const value = text.trim().replace(",", ".");
  if (value === "") return { ok: true, value: null };
  const match = /^(\d{1,4})(?:\.(\d{1,2}))?$/.exec(value);
  if (!match) {
    if (/^\d+\.\d{3,}$/.test(value)) return { ok: false, message: "Use at most two decimals." };
    return { ok: false, message: "Weight must be a number such as 62.5." };
  }
  const whole = match[1].replace(/^0+(?=\d)/, ""); // "007" -> "7", "0" stays
  const text2 = match[2] === undefined ? whole : `${whole}.${match[2]}`;
  return { ok: true, value: text2 };
}

/** A logged set as the input shape (the server's decimal string passes through untouched). */
export function toInput(set: WorkoutSetResponse): SessionSetInput {
  return { reps: set.reps, weight: set.weight };
}

/** The full list to send after adding a set at the end. Throws RangeError past the 20-set limit. */
export function withSetAdded(sets: readonly WorkoutSetResponse[], added: SessionSetInput): SessionSetInput[] {
  if (sets.length >= MAX_SETS_PER_ENTRY) throw new RangeError(`At most ${MAX_SETS_PER_ENTRY} sets per exercise`);
  return [...sets.map(toInput), added];
}

/** The full list with the set numbered `setNumber` (1-based) changed. Throws RangeError for an unknown number. */
export function withSetEdited(sets: readonly WorkoutSetResponse[], setNumber: number, edited: SessionSetInput): SessionSetInput[] {
  const index = sets.findIndex((set) => set.set_number === setNumber);
  if (index === -1) throw new RangeError(`No set ${setNumber}`);
  return sets.map((set, i) => (i === index ? edited : toInput(set)));
}

/** The full list without the set numbered `setNumber` (the server renumbers the rest from 1). */
export function withSetRemoved(sets: readonly WorkoutSetResponse[], setNumber: number): SessionSetInput[] {
  if (!sets.some((set) => set.set_number === setNumber)) throw new RangeError(`No set ${setNumber}`);
  return sets.filter((set) => set.set_number !== setNumber).map(toInput);
}
