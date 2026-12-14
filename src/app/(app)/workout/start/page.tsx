import type { Metadata } from "next";
import { StartView } from "@/components/workout/start-view";

export const metadata: Metadata = { title: "Start workout" };

export default function StartWorkoutPage() {
  return <StartView />;
}
