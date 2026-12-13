import type { ReactNode } from "react";

export function Stat({
  label,
  value,
  unit,
  icon,
  collapseUnit = false,
}: {
  label: string;
  value: string | number;
  unit?: string;
  icon: ReactNode;
  /** Hide the unit on very narrow screens (for long units such as "sessions"). */
  collapseUnit?: boolean;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="flex items-center gap-1.5 text-xs text-fg-muted">
        {/* Decorative: dropped on very narrow screens so the label is not cut off. */}
        <span className="flex max-[360px]:hidden">{icon}</span>
        <span className="truncate">{label}</span>
      </dt>
      <dd className="flex items-baseline gap-1">
        <span className="text-stat font-semibold tabular-nums">{value}</span>
        {unit ? (
          <span className={collapseUnit ? "text-sm text-fg-muted max-[420px]:hidden" : "text-sm text-fg-muted"}>
            {unit}
          </span>
        ) : null}
      </dd>
    </div>
  );
}

/** Same box as Stat (label line + stat line), so loading does not move anything. */
export function StatSkeleton() {
  return (
    <div className="flex min-w-0 flex-col gap-1" aria-hidden="true">
      <div className="flex h-4 items-center">
        <div className="h-2.5 w-16 animate-pulse-soft rounded-full bg-surface-raised" />
      </div>
      <div className="flex h-9 items-center">
        <div className="h-6 w-14 animate-pulse-soft rounded-md bg-surface-raised" />
      </div>
    </div>
  );
}
