import { Check, Circle, Moon, X } from "lucide-react";
import type { ReactNode } from "react";
import { Card, CardHeader } from "@/components/ui/card";
import { cn } from "@/lib/cn";
import type { WeekDayStatus, WeekDaySummary } from "@/types/dashboard";

const statusMeta: Record<
  WeekDayStatus,
  { text: string; textClass: string; icon: ReactNode }
> = {
  completed: {
    text: "Completed",
    textClass: "text-accent",
    icon: <Check className="size-4 text-accent" aria-hidden="true" />,
  },
  missed: {
    text: "Missed",
    textClass: "text-danger",
    icon: <X className="size-4 text-danger" aria-hidden="true" />,
  },
  today: {
    text: "Today",
    textClass: "text-fg",
    icon: <Circle className="size-4 fill-accent text-accent" aria-hidden="true" />,
  },
  upcoming: {
    text: "Upcoming",
    textClass: "text-fg-muted",
    icon: <Circle className="size-4 text-fg-subtle" aria-hidden="true" />,
  },
  rest: {
    text: "Rest day",
    textClass: "text-fg-subtle",
    icon: <Moon className="size-4 text-fg-subtle" aria-hidden="true" />,
  },
};

function countBy(week: WeekDaySummary[], status: WeekDayStatus): number {
  return week.filter((day) => day.status === status).length;
}

export function WeeklyOverview({ week }: { week: WeekDaySummary[] }) {
  return (
    <Card aria-labelledby="week-heading" className="animate-fade-up [animation-delay:120ms]">
      <CardHeader
        id="week-heading"
        title="This week"
        action={
          <span className="text-xs text-fg-subtle">
            {countBy(week, "completed")} done · {countBy(week, "missed")} missed ·{" "}
            {countBy(week, "rest")} rest
          </span>
        }
      />
      <ul className="flex flex-col">
        {week.map((day) => {
          const meta = statusMeta[day.status];
          const isToday = day.status === "today";
          return (
            <li
              key={day.weekday}
              aria-current={isToday ? "date" : undefined}
              className={cn(
                "flex min-h-11 items-center gap-3 rounded-control px-2.5",
                isToday && "bg-surface-raised",
              )}
            >
              <span className="w-9 text-sm font-medium text-fg-muted">{day.label}</span>
              <span
                className={cn(
                  "min-w-0 flex-1 truncate text-sm",
                  day.workoutName ? "text-fg" : "text-fg-subtle",
                )}
              >
                {day.workoutName ?? "Rest"}
              </span>
              <span className={cn("flex items-center gap-1.5 text-xs", meta.textClass)}>
                {meta.icon}
                {meta.text}
              </span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
