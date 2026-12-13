import type { Metadata } from "next";
import { ProgrammesView } from "@/components/programmes/programmes-view";
import { PageHeading } from "@/components/ui/page-heading";

export const metadata: Metadata = { title: "Programmes" };

export default function ProgrammesPage() {
  return (
    <>
      <PageHeading title="Programmes" description="Your active programme and its weekly schedule." />
      <div className="flex flex-col gap-4 lg:gap-5">
        <ProgrammesView />
      </div>
    </>
  );
}
