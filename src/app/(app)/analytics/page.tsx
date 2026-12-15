import type { Metadata } from "next";
import { AnalyticsView } from "@/components/analytics/analytics-view";
import { PageHeading } from "@/components/ui/page-heading";

export const metadata: Metadata = { title: "Analytics" };

export default function AnalyticsPage() {
  return (
    <>
      <PageHeading
        title="Analytics"
        description="How often you train, for how long and how much, week by week or month by month."
      />
      <AnalyticsView />
    </>
  );
}
