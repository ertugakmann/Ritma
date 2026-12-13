"use client";

import { Flame, Trophy } from "lucide-react";
import { ErrorState } from "@/components/ui/error-state";
import { getWorkoutStreak } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";
import { formatCalendarDateWithYear } from "@/lib/format";
import type { StreakResponse } from "@/types/analytics";
import { Stat, StatSkeleton } from "./stat";

// Module-level, so the reference never changes and the request is not repeated on re-render.
const loadStreak = (signal: AbortSignal) => getWorkoutStreak({ signal });

const GRID = "grid grid-cols-2 gap-3 sm:gap-6";

const STREAK_RULE = "Streak = consecutive planned workout days completed. Rest days don't break it.";
// Same words as the loaded note (a typical dated one), so the skeleton wraps onto as many
// lines as the real text does at every width.
const NOTE_PLACEHOLDER = `${STREAK_RULE} Counting since 30 Dec 2026 · last planned day done 30 Dec 2026.`;

function streakNote(data: StreakResponse): string {
  if (data.tracking_since === null) {
    return "Streaks start counting once you have an active programme.";
  }
  const parts = [`Counting since ${formatCalendarDateWithYear(data.tracking_since)}`];
  if (data.last_workout_date) parts.push(`last planned day done ${formatCalendarDateWithYear(data.last_workout_date)}`);
  return `${parts.join(" · ")}.`;
}

export function StreakSection() {
  const resource = useApiResource(loadStreak);

  if (resource.status === "loading") {
    return (
      <div role="status" aria-label="Loading streak">
        <div className={GRID}>
          <StatSkeleton />
          <StatSkeleton />
        </div>
        <p aria-hidden="true" className="invisible mt-3 text-xs">
          {NOTE_PLACEHOLDER}
        </p>
      </div>
    );
  }
  if (resource.status === "error") {
    return <ErrorState compact title="Could not load your streak" error={resource.error} onRetry={resource.retry} />;
  }

  const { data } = resource;
  return (
    <>
      <dl className={GRID}>
        <Stat
          label="Current"
          value={data.current_streak}
          unit="days"
          collapseUnit
          icon={<Flame className="size-3.5 text-warning" aria-hidden="true" />}
        />
        <Stat
          label="Longest"
          value={data.longest_streak}
          unit="days"
          collapseUnit
          icon={<Trophy className="size-3.5" aria-hidden="true" />}
        />
      </dl>
      <p className="mt-3 text-xs text-fg-subtle">
        {STREAK_RULE} {streakNote(data)}
      </p>
    </>
  );
}
