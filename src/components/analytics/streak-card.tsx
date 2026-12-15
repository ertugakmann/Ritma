"use client";

import { StreakSection } from "@/components/dashboard/streak-section";
import { Card, CardHeader } from "@/components/ui/card";
import { getWorkoutStreak } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";

// Module-level, so the reference never changes and the request is not repeated on re-render.
const loadStreak = (signal: AbortSignal) => getWorkoutStreak({ signal });

/** The dashboard's streak, here with its own request: it does not depend on the selected range. */
export function StreakCard() {
  const resource = useApiResource(loadStreak);
  return (
    <Card aria-labelledby="analytics-streak-heading" className="animate-fade-up">
      <CardHeader id="analytics-streak-heading" title="Streak" />
      <StreakSection resource={resource} />
    </Card>
  );
}
