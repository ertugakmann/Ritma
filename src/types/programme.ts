import type { MuscleGroup, Weekday } from "./common";

/**
 * PLANNED training. A programme says what the user intends to do.
 * It never records what actually happened — see `session.ts` for that.
 */
export interface PlannedExercise {
  id: string;
  name: string;
  muscleGroup: MuscleGroup;
  plannedSets: number;
  /** Free text so ranges ("8-10") and fixed targets ("5") both fit. */
  repTarget: string;
}

export interface ProgrammeDay {
  id: string;
  name: string;
  /** `null` means the day is not tied to a fixed weekday. */
  weekday: Weekday | null;
  estimatedMinutes: number;
  exercises: PlannedExercise[];
}

export interface Programme {
  id: string;
  name: string;
  days: ProgrammeDay[];
}
