import type { ProgrammeDay } from "@/types/programme";

export interface ProgrammeDaySummary {
  exerciseCount: number;
  totalPlannedSets: number;
}

/** Derives headline numbers for a planned workout from its exercises. */
export function summarizeProgrammeDay(day: ProgrammeDay): ProgrammeDaySummary {
  return {
    exerciseCount: day.exercises.length,
    totalPlannedSets: day.exercises.reduce((sum, e) => sum + e.plannedSets, 0),
  };
}
