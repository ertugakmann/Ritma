import type { Metadata } from "next";
import { ActiveWorkout } from "@/components/workout/active-workout";

export const metadata: Metadata = { title: "Workout" };

export default function ActiveWorkoutPage() {
  return <ActiveWorkout />;
}
