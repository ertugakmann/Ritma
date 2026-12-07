import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

type BadgeTone = "neutral" | "accent" | "warning" | "danger";

const tones: Record<BadgeTone, string> = {
  neutral: "bg-surface-raised text-fg-muted border-border",
  accent: "bg-accent-soft text-accent border-transparent",
  warning: "bg-warning-soft text-warning border-transparent",
  danger: "bg-danger-soft text-danger border-transparent",
};

export function Badge({
  tone = "neutral",
  children,
}: {
  tone?: BadgeTone;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-label font-medium uppercase",
        tones[tone],
      )}
    >
      {children}
    </span>
  );
}
