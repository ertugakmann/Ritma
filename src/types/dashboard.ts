import type { MuscleGroup, Weekday } from "./common";
import type { ProgrammeDay } from "./programme";
import type { WorkoutSession } from "./session";

/** View models consumed by the dashboard. Phase 1 fills them from mock data. */

export interface StreakOverview {
  currentStreakSessions: number;
  longestStreakSessions: number;
  totalCompletedWorkouts: number;
  /** Share of planned sessions completed over the window, 0–100. */
  consistencyPercent: number;
  consistencyWindowWeeks: number;
}

export type WeekDayStatus =
  | "completed"
  | "today"
  | "upcoming"
  | "rest"
  | "missed";

export interface WeekDaySummary {
  weekday: Weekday;
  label: string;
  /** Planned workout name, or null on a planned rest day. */
  workoutName: string | null;
  status: WeekDayStatus;
}

export interface RecentSession {
  session: WorkoutSession;
  totalSets: number;
  totalVolumeKg: number;
}

export interface MuscleGroupVolume {
  muscleGroup: MuscleGroup;
  sets: number;
}

export interface WeeklyFrequencyPoint {
  label: string;
  sessions: number;
  isCurrent: boolean;
}

export interface QuickInsights {
  plannedSessionsThisWeek: number;
  completedSessionsThisWeek: number;
  recentWeeks: WeeklyFrequencyPoint[];
  muscleVolume: MuscleGroupVolume[];
}

export interface DashboardData {
  streak: StreakOverview;
  todaysWorkout: ProgrammeDay | null;
  week: WeekDaySummary[];
  recentSessions: RecentSession[];
  insights: QuickInsights;
}
