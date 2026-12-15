import { MAX_NAME_LENGTH } from "../api/programmes.ts";
import type { Parsed } from "../workout/sets.ts";

/**
 * Checks a programme or day name the way the backend's `clean_text` + length rule does
 * (backend/app/schemas/text.py and programme.py), so a mistake is reported before a request is
 * sent. The backend stays the authority: this only returns the same cleaned text it would store.
 *
 *   NFC-normalised, runs of whitespace become one space, trimmed; 1 to 100 characters (counted in
 *   code points, like Python's len); no control, invisible or text-direction characters.
 */

/** The backend's cheap cap on the raw text, before cleaning. */
const MAX_RAW_LENGTH = 500;

const INVISIBLE = /[​﻿‪-‮⁦-⁩]/u;
const CONTROL = /[\p{Cc}\p{Cs}]/u;

const length = (text: string) => [...text].length;

/** `what` names the field in the messages, e.g. "programme name". */
export function parseName(text: string, what = "name"): Parsed<string> {
  if (length(text) > MAX_RAW_LENGTH) return { ok: false, message: `Use at most ${MAX_NAME_LENGTH} characters.` };
  const normalized = text.normalize("NFC");
  // Before whitespace is collapsed: JavaScript counts U+FEFF as whitespace, the backend does not.
  if (INVISIBLE.test(normalized)) return { ok: false, message: `The ${what} contains invisible characters.` };
  const cleaned = normalized.replace(/\s+/gu, " ").trim();
  if (CONTROL.test(cleaned)) return { ok: false, message: `The ${what} contains characters that are not allowed.` };
  if (cleaned === "") return { ok: false, message: `Enter a ${what}.` };
  if (length(cleaned) > MAX_NAME_LENGTH) return { ok: false, message: `Use at most ${MAX_NAME_LENGTH} characters.` };
  return { ok: true, value: cleaned };
}
