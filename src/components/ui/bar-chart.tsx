"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/cn";
import { axisLabelWidth, labelIndexes, showBarValues } from "@/lib/analytics/chart-data";
import type { BarChartPoint } from "@/lib/analytics/chart-data";

interface BarChartProps {
  points: readonly BarChartPoint[];
  /** Names the chart for screen readers, e.g. "Sessions per week". */
  label: string;
  /** Taller bars, for a card whose chart is its main content. */
  tall?: boolean;
  className?: string;
}

/**
 * Small column chart drawn with divs, in the dashboard's own colours: the current period is
 * accent, the rest are muted. Bars are scaled to the largest value (never to zero), and a
 * zero still shows as a short stub. Fixed height, so loading and loaded states match.
 *
 * It measures its own width, so that on a narrow screen
 * - the axis labels shown are only as many as fit (labelIndexes): the first is flush with the
 *   left edge, the last flush with the right edge and the rest centred, so none leaves the chart;
 * - a value above a bar is shown only when it fits in its bar's share of the width (showBarValues).
 * A point may carry its own `valueLabel` (e.g. "12.5k"). Every bar keeps its full description for
 * screen readers and as a tooltip, so nothing depends on the visible labels.
 */
export function BarChart({ points, label, tall = false, className }: BarChartProps) {
  const ref = useRef<HTMLUListElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    // Fires once when observing starts, then on every resize. contentRect excludes the padding.
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const peak = Math.max(...points.map((p) => p.value), 1);
  const showValues = showBarValues(points, width);
  const labelled = useMemo(
    () => new Set(labelIndexes(points.length, width, axisLabelWidth(points))),
    [points, width],
  );
  const last = points.length - 1;

  return (
    <ul
      ref={ref}
      className={cn("flex items-end", tall ? "h-36" : "h-20", points.length <= 7 ? "gap-2" : points.length <= 14 ? "gap-1" : points.length > 30 ? "gap-px" : "gap-0.5", className)}
      aria-label={label}
    >
      {points.map((point, index) => (
        <li key={point.key} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5">
          {showValues ? (
            <span className="whitespace-nowrap text-xs tabular-nums text-fg-muted" aria-hidden="true">
              {point.valueLabel ?? point.value}
            </span>
          ) : null}
          <span
            role="img"
            aria-label={point.description}
            title={point.description}
            className={cn("w-full rounded-sm", point.isCurrent ? "bg-accent" : "bg-border-strong")}
            style={{ height: `${(point.value / peak) * 100}%`, minHeight: 4 }}
          />
          {/* A label is wider than a narrow bar, so it spills sideways: flush left on the first
              bar and flush right on the last, so it can never pass the chart's edge. */}
          <span
            className={cn(
              "whitespace-nowrap text-[10px] text-fg-subtle",
              points.length > 1 && index === 0 && "self-start",
              points.length > 1 && index === last && "self-end",
            )}
            aria-hidden="true"
          >
            {labelled.has(index) ? point.label : " "}
          </span>
        </li>
      ))}
    </ul>
  );
}
