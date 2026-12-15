"use client";

import { useCallback, useMemo } from "react";
import type { ReactNode } from "react";
import { getWorkoutStreak } from "@/lib/api/analytics";
import { getCurrentSession, getSessionHistory } from "@/lib/api/sessions";
import { useApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { loadActiveProgramme } from "@/lib/dashboard/load-programme";
import { collectSessionsSince } from "@/lib/dashboard/overview";
import type { WeekSessions } from "@/lib/dashboard/overview";
import { currentWeek } from "@/lib/week";
import type { CurrentWeek } from "@/lib/week";
import { useNow } from "@/lib/use-now";
import { StreakOverview } from "./streak-overview";
import { TodaysWorkout } from "./todays-workout";
import { WeeklyOverview } from "./weekly-overview";

// Module-level, so the references never change and the requests are not repeated on re-render.
const loadStreak = (signal: AbortSignal) => getWorkoutStreak({ signal });

/**
 * Owns every request the top of the dashboard shares, so each is made once: the streak (also
 * gives the tracking start date), the active programme (today's workout and the planned days),
 * and the sessions (the in-progress one plus this week's history). Each fails and retries on
 * its own. `rest` is the part of the grid that needs none of them.
 */
export function LiveDashboard({ rest }: { rest: ReactNode }) {
  const auth = useAuth();
  const timeZone = auth.status === "authenticated" ? auth.user.timezone : null;

  // Replaced at the user's midnight (like the header's date), so "today" never goes stale while the page stays open.
  const now = useNow(timeZone);
  const week = useMemo<CurrentWeek | null>(() => {
    if (!timeZone) return null;
    try {
      return currentWeek(timeZone, now);
    } catch {
      return null; // an unknown timezone: shown as an error in the cards
    }
  }, [timeZone, now]);
  const weekStart = week?.start ?? null;

  const loadSessions = useCallback(
    async (signal: AbortSignal): Promise<WeekSessions> => {
      if (weekStart === null) throw new RangeError("No week to load");
      const [current, sessions] = await Promise.all([
        getCurrentSession({ signal }),
        collectSessionsSince(
          (before) => getSessionHistory({ limit: 100, before }, { signal }),
          weekStart,
        ),
      ]);
      return { current, sessions };
    },
    [weekStart],
  );

  const streak = useApiResource(loadStreak);
  const programme = useApiResource(loadActiveProgramme);
  const sessions = useApiResource(loadSessions);

  return (
    <div className="grid gap-4 lg:grid-cols-5 lg:gap-5">
      <div className="lg:col-span-5">
        <StreakOverview streak={streak} />
      </div>
      <div className="lg:col-span-3">
        <TodaysWorkout programme={programme} sessions={sessions} week={week} />
      </div>
      <div className="lg:col-span-2">
        <WeeklyOverview programme={programme} sessions={sessions} streak={streak} week={week} />
      </div>
      {rest}
    </div>
  );
}
