"use client";

import { cn } from "@/lib/cn";
import { PERIOD_PRESETS, defaultChoiceFor, periodsText } from "@/lib/analytics/ranges";
import type { RangeChoice } from "@/lib/analytics/ranges";
import type { Granularity } from "@/types/analytics";

const GRANULARITIES: readonly { value: Granularity; label: string }[] = [
  { value: "week", label: "Weekly" },
  { value: "month", label: "Monthly" },
];

const GROUP = "grid gap-1 rounded-control bg-surface-raised p-1";

function SegmentButton({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        "min-h-10 rounded-[calc(var(--radius-control)-2px)] px-2 text-sm font-medium transition",
        pressed ? "bg-surface text-fg shadow-sm" : "text-fg-muted hover:text-fg",
      )}
    >
      {children}
    </button>
  );
}

/**
 * Weekly or monthly, and how many of them. Switching the grouping starts at 12 of the new unit
 * rather than carrying the old count into a different scale (26 weeks is not 26 months).
 */
export function RangeControls({ choice, onChange }: { choice: RangeChoice; onChange: (choice: RangeChoice) => void }) {
  const unit = choice.granularity === "week" ? "weeks" : "months";
  const presets = PERIOD_PRESETS[choice.granularity];
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div role="group" aria-label="Group by" className={cn(GROUP, "grid-cols-2 sm:w-56")}>
        {GRANULARITIES.map(({ value, label }) => (
          <SegmentButton
            key={value}
            pressed={value === choice.granularity}
            onClick={() => value !== choice.granularity && onChange(defaultChoiceFor(value))}
          >
            {label}
          </SegmentButton>
        ))}
      </div>
      <div role="group" aria-label={`Number of ${unit}`} className={cn(GROUP, "grid-cols-3 sm:w-72")}>
        {presets.map((periods) => (
          <SegmentButton
            key={periods}
            pressed={periods === choice.periods}
            onClick={() => onChange({ granularity: choice.granularity, periods })}
          >
            {periodsText(choice.granularity, periods)}
          </SegmentButton>
        ))}
      </div>
    </div>
  );
}
