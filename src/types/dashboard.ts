import type { WorkoutSession } from "./session";

/** View models consumed by the dashboard. Phase 1 fills them from mock data. */

export interface RecentSession {
  session: WorkoutSession;
  totalSets: number;
  totalVolumeKg: number;
}

export interface DashboardData {
  recentSessions: RecentSession[];
}
