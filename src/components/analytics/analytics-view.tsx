"use client";

import { useCallback, useMemo, useState } from "react";
import { getTrainingVolume, getWorkoutFrequency } from "@/lib/api/analytics";
import type { ApiResource } from "@/lib/api/use-resource";
import { useApiResource } from "@/lib/api/use-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { frequencyViews, volumeView } from "@/lib/analytics/metric-view";
import type { MetricView } from "@/lib/analytics/metric-view";
import { DEFAULT_CHOICE, periodRange, periodsText } from "@/lib/analytics/ranges";
import type { RangeChoice } from "@/lib/analytics/ranges";
import { localDateIn } from "@/lib/dates";
import { formatCalendarDateWithYear } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import { MetricCard } from "./metric-card";
import { RangeControls } from "./range-controls";
import { StreakCard } from "./streak-card";

/** The same request state, with the data narrowed to one part of it. */
function pick<T>(resource: ApiResource<T>, select: (data: T) => MetricView): ApiResource<MetricView> {
  return resource.status === "success" ? { ...resource, data: select(resource.data) } : resource;
}

/**
 * The Analytics overview. It owns the selected range, so every card shows the same weeks or
 * months. "Today" is the date in the user's timezone (never the browser's) and moves on at the
 * user's midnight, which re-requests the data. The range is sent as from/to and the backend
 * widens it to whole weeks or months, so the last bucket is always the current, incomplete one.
 */
export function AnalyticsView() {
  const auth = useAuth();
  const timeZone = auth.status === "authenticated" ? auth.user.timezone : null;
  const now = useNow(timeZone);
  const [choice, setChoice] = useState<RangeChoice>(DEFAULT_CHOICE);
  const { granularity, periods } = choice;

  const today = useMemo(() => {
    if (!timeZone) return null;
    try {
      return localDateIn(timeZone, now);
    } catch {
      return null; // an unknown timezone: shown as an error in the cards
    }
  }, [timeZone, now]);
  const range = useMemo(() => (today ? periodRange({ granularity, periods }, today) : null), [granularity, periods, today]);
  const from = range?.from;
  const to = range?.to;

  const loadFrequency = useCallback(
    async (signal: AbortSignal) => {
      if (!today || !from || !to) throw new RangeError("No range to load");
      const { buckets } = await getWorkoutFrequency({ granularity, from, to }, { signal });
      return frequencyViews(buckets, granularity, today);
    },
    [granularity, from, to, today],
  );
  const loadVolume = useCallback(
    async (signal: AbortSignal) => {
      if (!today || !from || !to) throw new RangeError("No range to load");
      const { buckets } = await getTrainingVolume({ granularity, from, to }, { signal });
      return volumeView(buckets, granularity, today);
    },
    [granularity, from, to, today],
  );
  const frequency = useApiResource(loadFrequency);
  const volume = useApiResource(loadVolume);

  const unit = granularity === "week" ? "week" : "month";
  const coverage = `in the last ${periodsText(granularity, periods)} (this ${unit} so far included)`;

  return (
    <div className="flex flex-col gap-4 lg:gap-5">
      <div className="flex flex-col gap-2">
        <RangeControls choice={choice} onChange={setChoice} />
        {from && to ? (
          <p className="text-xs text-fg-muted">
            {formatCalendarDateWithYear(from)} to {formatCalendarDateWithYear(to)}. Dates follow your profile timezone.
          </p>
        ) : null}
      </div>
      <StreakCard />
      <div className="grid gap-4 lg:grid-cols-2 lg:gap-5">
        <MetricCard
          id="analytics-sessions"
          title="Workout frequency"
          resource={pick(frequency, (d) => d.sessions)}
          coverage={coverage}
          empty={{ title: "No completed workouts in this range", description: "Finish a workout and it will show up here." }}
          note="Counts completed workouts only. Abandoned and in-progress sessions are left out."
        />
        <MetricCard
          id="analytics-time"
          title="Training time"
          resource={pick(frequency, (d) => d.time)}
          coverage={coverage}
          empty={{ title: "No training time in this range", description: "Time is counted from completed workouts." }}
          note="Time from start to finish of each completed workout, so one left running counts in full."
        />
        <MetricCard
          className="lg:col-span-2"
          id="analytics-volume"
          title="Training volume"
          resource={volume}
          coverage={coverage}
          empty={{
            title: "No volume in this range",
            description: "Volume needs completed sets with reps and a weight above zero.",
          }}
          note="Reps × weight, from sets with at least 1 rep and a weight above 0. Bodyweight sets add nothing."
        />
      </div>
    </div>
  );
}
