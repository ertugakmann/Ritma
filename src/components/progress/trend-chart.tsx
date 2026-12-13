"use client";

import { useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/cn";
import { formatAxisValue, scaleX, scaleY, valueDomain, xTickIndexes, yTickValues } from "@/lib/progress/trend";
import type { TrendPoint } from "@/lib/progress/trend";

export const TREND_CHART_HEIGHT = 180;

const MARGIN = { top: 12, right: 12, bottom: 26 };
const CHAR_WIDTH = 6; // average width of a 10px digit, for sizing the value labels
const TICK_SPACING = 64; // minimum pixels between date labels
const TICK_SPACING_WITH_YEAR = 112; // the first and last labels are edge-aligned, so they need more room

interface TrendChartProps {
  points: readonly TrendPoint[];
  /** Whether the points' axis labels include the year (they are wider, so need more room). */
  labelsHaveYear: boolean;
  /** Short name of what is plotted, with its unit, e.g. "Top weight (kg)". */
  label: string;
  /** One sentence summarising the trend, for screen readers. */
  summary: string;
  className?: string;
}

/**
 * A small line chart drawn with SVG, one dot per session, oldest on the left. It is drawn at
 * the container's real pixel width, so text stays the same size on every screen. The vertical
 * axis is labelled with the highest and lowest value, and the horizontal axis with as many
 * dates as fit without overlapping. Each dot has a tooltip, and the sessions are also listed
 * in text by the parent, so nothing depends on seeing or hovering the chart.
 */
export function TrendChart({ points, labelsHaveYear, label, summary, className }: TrendChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const titleId = useId();
  const descId = useId();

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    // Fires once when observing starts, then on every resize.
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={containerRef} className={cn("w-full", className)} style={{ height: TREND_CHART_HEIGHT }}>
      {width > 0 ? <Plot width={width} points={points} labelsHaveYear={labelsHaveYear} label={label} summary={summary} titleId={titleId} descId={descId} /> : null}
    </div>
  );
}

function Plot({
  width,
  points,
  labelsHaveYear,
  label,
  summary,
  titleId,
  descId,
}: {
  width: number;
  points: readonly TrendPoint[];
  labelsHaveYear: boolean;
  label: string;
  summary: string;
  titleId: string;
  descId: string;
}) {
  const values = points.map((p) => p.value);
  const domain = valueDomain(values);
  const yTicks = yTickValues(values);
  const longest = Math.max(...yTicks.map((v) => formatAxisValue(v).length));
  const left = Math.max(28, longest * CHAR_WIDTH + 12);
  const plotWidth = Math.max(1, width - left - MARGIN.right);
  const plotHeight = TREND_CHART_HEIGHT - MARGIN.top - MARGIN.bottom;

  const coords = points.map((p, i) => ({
    x: scaleX(i, points.length, left, plotWidth),
    y: scaleY(p.value, domain, MARGIN.top, plotHeight),
  }));
  const labelled = xTickIndexes(points.length, plotWidth, labelsHaveYear ? TICK_SPACING_WITH_YEAR : TICK_SPACING);
  const radius = points.length > 60 ? 2 : 3.5;
  const lastIndex = points.length - 1;

  return (
    <svg
      width={width}
      height={TREND_CHART_HEIGHT}
      viewBox={`0 0 ${width} ${TREND_CHART_HEIGHT}`}
      role="img"
      aria-labelledby={titleId}
      aria-describedby={descId}
      className="block overflow-hidden"
    >
      <title id={titleId}>{label}</title>
      <desc id={descId}>{summary}</desc>

      {yTicks.map((value) => {
        const y = scaleY(value, domain, MARGIN.top, plotHeight);
        return (
          <g key={value}>
            <line x1={left} x2={width - MARGIN.right} y1={y} y2={y} className="stroke-border" strokeDasharray="3 3" />
            <text x={left - 6} y={y + 3.5} textAnchor="end" fontSize={10} className="fill-fg-subtle tabular-nums">
              {formatAxisValue(value)}
            </text>
          </g>
        );
      })}

      {points.length > 1 ? (
        <polyline
          points={coords.map((c) => `${c.x},${c.y}`).join(" ")}
          fill="none"
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
          className="stroke-accent"
        />
      ) : null}

      {points.map((p, i) => (
        <circle
          key={p.key}
          cx={coords[i].x}
          cy={coords[i].y}
          r={i === lastIndex ? radius + 1 : radius}
          className={i === lastIndex ? "fill-accent stroke-surface stroke-2" : "fill-accent"}
        >
          <title>{p.description}</title>
        </circle>
      ))}

      {labelled.map((i) => (
        <text
          key={points[i].key}
          x={coords[i].x}
          y={TREND_CHART_HEIGHT - 8}
          textAnchor={points.length === 1 ? "middle" : i === 0 ? "start" : i === lastIndex ? "end" : "middle"}
          fontSize={10}
          className="fill-fg-subtle"
        >
          {points[i].xLabel}
        </text>
      ))}
    </svg>
  );
}
