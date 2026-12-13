import type { Metadata } from "next";
import { ProgressSummary } from "@/components/progress/progress-summary";
import { RecordsAndTrends } from "@/components/progress/records-and-trends";
import { PageHeading } from "@/components/ui/page-heading";

export const metadata: Metadata = { title: "Progress" };

export default function ProgressPage() {
  return (
    <>
      <PageHeading
        title="Progress"
        description="Totals from your completed workouts, so you can see how your training adds up."
      />
      <div className="flex flex-col gap-4 lg:gap-5">
        <ProgressSummary />
        <RecordsAndTrends />
      </div>
    </>
  );
}
