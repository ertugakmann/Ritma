import { Card, CardHeader } from "@/components/ui/card";
import { StreakSection } from "./streak-section";
import { SummarySection } from "./summary-section";

/**
 * The streak and the training summary come from two different endpoints. Each section
 * loads, fails and retries on its own, so one failing never hides the other.
 */
export function StreakOverview() {
  return (
    <Card aria-labelledby="streak-heading" className="animate-fade-up">
      <CardHeader id="streak-heading" title="Streak" />
      <StreakSection />
      <div className="mt-4 border-t border-border pt-4">
        <SummarySection />
      </div>
    </Card>
  );
}
