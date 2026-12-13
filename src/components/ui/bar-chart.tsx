import { cn } from "@/lib/cn";
import type { BarChartPoint } from "@/lib/analytics/chart-data";

interface BarChartProps {
  points: readonly BarChartPoint[];
  /** Names the chart for screen readers, e.g. "Sessions per week". */
  label: string;
  className?: string;
}

/**
 * Small column chart drawn with divs, in the dashboard's own colours: the current period is
 * accent, the rest are muted. Bars are scaled to the largest value (never to zero), and a
 * zero still shows as a short stub. Fixed height, so loading and loaded states match.
 */
export function BarChart({ points, label, className }: BarChartProps) {
  const peak = Math.max(...points.map((p) => p.value), 1);
  return (
    <ul className={cn("flex h-20 items-end gap-2", className)} aria-label={label}>
      {points.map((point) => (
        <li key={point.key} className="flex h-full flex-1 flex-col items-center justify-end gap-1.5">
          <span className="text-xs tabular-nums text-fg-muted" aria-hidden="true">
            {point.value}
          </span>
          <span
            role="img"
            aria-label={point.description}
            className={cn("w-full rounded-sm", point.isCurrent ? "bg-accent" : "bg-border-strong")}
            style={{ height: `${(point.value / peak) * 100}%`, minHeight: 4 }}
          />
          <span className="text-[10px] text-fg-subtle" aria-hidden="true">
            {point.label}
          </span>
        </li>
      ))}
    </ul>
  );
}
