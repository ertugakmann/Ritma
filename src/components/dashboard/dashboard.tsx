import { PageHeading } from "@/components/ui/page-heading";
import { LiveDashboard } from "./live-dashboard";
import { QuickInsights } from "./quick-insights";
import { RecentActivity } from "./recent-activity";

export function Dashboard() {
  return (
    <>
      <PageHeading title="Today" />
      <LiveDashboard
        rest={
          <>
            <div className="lg:col-span-3">
              <QuickInsights />
            </div>
            <div className="lg:col-span-2">
              <RecentActivity />
            </div>
          </>
        }
      />
    </>
  );
}
