import { Info } from "lucide-react";
import { PageHeading } from "@/components/ui/page-heading";
import type { DashboardData } from "@/types/dashboard";
import { LiveDashboard } from "./live-dashboard";
import { QuickInsights } from "./quick-insights";
import { RecentActivity } from "./recent-activity";

export function Dashboard({ data }: { data: DashboardData }) {
  return (
    <>
      <PageHeading title="Today" />
      <p className="-mt-3 mb-5 flex items-start gap-2 text-xs text-fg-subtle">
        <Info className="mt-px size-3.5 shrink-0" aria-hidden="true" />
        Everything here is real except recent activity, which is still sample data.
      </p>
      <LiveDashboard
        rest={
          <>
            <div className="lg:col-span-3">
              <QuickInsights />
            </div>
            <div className="lg:col-span-2">
              <RecentActivity sessions={data.recentSessions} />
            </div>
          </>
        }
      />
    </>
  );
}
