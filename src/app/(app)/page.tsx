import { io } from "next/cache";
import { Dashboard } from "@/components/dashboard/dashboard";
import { buildMockDashboard } from "@/lib/mock/dashboard";

export default async function HomePage() {
  // The sample data is relative to today, so render per request (loading.tsx
  // covers the wait). Replace with a real API call in a later phase.
  await io();
  return <Dashboard data={buildMockDashboard(new Date())} />;
}
