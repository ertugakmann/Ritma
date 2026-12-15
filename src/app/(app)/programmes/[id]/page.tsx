import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ProgrammeDetail } from "@/components/programmes/programme-detail";
import { MAX_ID } from "@/lib/api/query";

export const metadata: Metadata = { title: "Programme" };

export default async function ProgrammePage({ params }: PageProps<"/programmes/[id]">) {
  const { id } = await params;
  // Only a plain positive integer the backend could hold; anything else can't be a programme.
  if (!/^[1-9]\d{0,9}$/.test(id) || Number(id) > MAX_ID) notFound();
  return <ProgrammeDetail programmeId={Number(id)} />;
}
