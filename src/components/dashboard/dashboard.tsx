import { Info } from "lucide-react";
import { PageHeading } from "@/components/ui/page-heading";
import type { DashboardData } from "@/types/dashboard";
import { QuickInsights } from "./quick-insights";
import { RecentActivity } from "./recent-activity";
import { StreakOverview } from "./streak-overview";
import { TodaysWorkout } from "./todays-workout";
import { WeeklyOverview } from "./weekly-overview";

export function Dashboard({ data }: { data: DashboardData }) {
  return (
    <>
      <PageHeading title="Today" />
      <p className="-mt-3 mb-5 flex items-start gap-2 text-xs text-fg-subtle">
        <Info className="mt-px size-3.5 shrink-0" aria-hidden="true" />
        Your streak, training summary and weekly frequency are real. Today&apos;s workout, this week and recent activity are still sample data.
      </p>
      <div className="grid gap-4 lg:grid-cols-5 lg:gap-5">
        <div className="lg:col-span-5">
          <StreakOverview />
        </div>
        <div className="lg:col-span-3">
          <TodaysWorkout workout={data.todaysWorkout} />
        </div>
        <div className="lg:col-span-2">
          <WeeklyOverview week={data.week} />
        </div>
        <div className="lg:col-span-3">
          <QuickInsights />
        </div>
        <div className="lg:col-span-2">
          <RecentActivity sessions={data.recentSessions} />
        </div>
      </div>
    </>
  );
}
