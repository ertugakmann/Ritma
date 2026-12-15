import type { createLock } from "../workout/lock.ts";
import { describeProgrammeError } from "./messages.ts";
import type { ProgrammeAction, ProgrammeFailure } from "./messages.ts";

export type ActionOutcome<T> =
  | { kind: "done"; value: T }
  | { kind: "failed"; failure: ProgrammeFailure }
  /** Another action was already running, so this one did not start. */
  | { kind: "busy" };

/**
 * Runs one programme mutation under `lock`: if another is running it does nothing (so a double
 * press can never send a change twice), and a failure becomes a fixed sentence plus what the screen
 * should do about it, never a thrown error. Nothing here retries.
 */
export async function performProgrammeAction<T>(
  lock: ReturnType<typeof createLock>,
  action: ProgrammeAction,
  call: () => Promise<T>,
): Promise<ActionOutcome<T>> {
  const outcome = await lock.run<ActionOutcome<T>>(async () => {
    try {
      return { kind: "done", value: await call() };
    } catch (error) {
      return { kind: "failed", failure: describeProgrammeError(action, error) };
    }
  });
  return outcome ?? { kind: "busy" };
}
