import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";

export const metadata: Metadata = { title: "Analytics" };

export default function AnalyticsPage() {
  return <ComingSoon title="Analytics" description="Muscle group volume and training trends are planned for a later release. Your recorded workouts are already counted in Progress." />;
}
