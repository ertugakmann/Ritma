import { History } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { formatCalendarDate, formatMinutes, formatVolumeKg } from "@/lib/format";
import type { RecentSession } from "@/types/dashboard";

export function RecentActivity({ sessions }: { sessions: RecentSession[] }) {
  return (
    <Card aria-labelledby="recent-heading" className="animate-fade-up [animation-delay:240ms]">
      <CardHeader id="recent-heading" title="Recent activity" />
      {sessions.length === 0 ? (
        <EmptyState
          icon={<History className="size-5" aria-hidden="true" />}
          title="No workouts yet"
          description="Completed workouts will appear here."
        />
      ) : (
        <ul className="divide-y divide-border">
          {sessions.map(({ session, totalSets, totalVolumeKg }) => (
            <li key={session.id} className="flex flex-col gap-0.5 py-3 first:pt-0 last:pb-0">
              <div className="flex items-baseline justify-between gap-3">
                <span className="truncate text-sm font-medium">{session.name}</span>
                <time
                  dateTime={session.date}
                  className="shrink-0 text-xs text-fg-muted"
                >
                  {formatCalendarDate(session.date)}
                </time>
              </div>
              <p className="text-xs tabular-nums text-fg-muted">
                {totalSets} sets · {formatVolumeKg(totalVolumeKg)} ·{" "}
                {formatMinutes(session.durationMinutes)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
