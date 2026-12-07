import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";

export const metadata: Metadata = { title: "Progress" };

export default function ProgressPage() {
  return <ComingSoon title="Progress" description="Body measurements and progress tracking will live here in a later phase." />;
}
