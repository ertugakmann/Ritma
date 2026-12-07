/**
 * COMPLETED training. A session is a workout that was actually performed and
 * an exercise set is one recorded piece of performance within it.
 * Both are separate from the planned `Programme` types on purpose.
 */
export interface WorkoutSession {
  id: string;
  /** The programme day it was based on, if any. Sessions can be ad hoc. */
  programmeDayId: string | null;
  name: string;
  /** ISO date (YYYY-MM-DD). */
  date: string;
  durationMinutes: number;
}

export interface ExerciseSet {
  id: string;
  sessionId: string;
  exerciseName: string;
  setNumber: number;
  reps: number;
  weightKg: number;
}
