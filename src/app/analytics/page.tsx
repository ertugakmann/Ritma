import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";

export const metadata: Metadata = { title: "Analytics" };

export default function AnalyticsPage() {
  return <ComingSoon title="Analytics" description="Muscle group volume and training trends will live here once workouts can be recorded." />;
}
