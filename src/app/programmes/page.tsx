import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";

export const metadata: Metadata = { title: "Programmes" };

export default function ProgrammesPage() {
  return <ComingSoon title="Programmes" description="Create, edit and import your training programmes here. The programme builder arrives in a later phase." />;
}
